"""Possible duplicates: the same company and a similar title. Triage makes the final call."""

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import timedelta
from difflib import SequenceMatcher

from cv_job_scout.models import PossibleDuplicate, Vacancy

# A role no source has listed for this long and that comes back is open again, not a duplicate.
DUPLICATE_WINDOW = timedelta(days=60)
LEGAL_SUFFIX = re.compile(
    r" (ltd|limited|inc|incorporated|llc|gmbh|plc|ag|bv|nv|oy|ab|sa|srl|sl|corp|corporation|co|kft|sro|as|ou"
    r"|sp z oo|pte)$"
)
# Titles at least this alike, spaces aside, are similar: "Full Stack" is "Fullstack".
TITLE_SIMILARITY = 0.85
# One source may leave the level out, and it says nothing about the role.
LEVEL_WORDS = {"senior", "sr", "middle", "mid"}


def find_possible_duplicates(
    queue: Sequence[Vacancy], judged: Sequence[Vacancy]
) -> dict[str, list[Vacancy]]:
    """By the key of each queued vacancy, its possible duplicates: judged vacancies and the queued ones before it.

    None is offered a later one, so two vacancies of one run cannot drop each other.
    """
    earlier: defaultdict[str, list[Vacancy]] = defaultdict(list)
    for vacancy in judged:
        earlier[normalize_company(vacancy.company)].append(vacancy)
    found: dict[str, list[Vacancy]] = {}
    for queued in queue:
        company = normalize_company(queued.company)
        # Without a company there is no telling whose role it is.
        same_company = earlier[company] if company else []
        found[queued.key] = [
            vacancy for vacancy in same_company if have_similar_titles(vacancy, queued)
        ]
        same_company.append(queued)
    return found


def with_similar_together(
    queue: Sequence[Vacancy], found: Mapping[str, Sequence[Vacancy]]
) -> list[Vacancy]:
    """The queue with each vacancy moved up to its possible duplicates there.

    In one batch they need no text of each other, and batches that run at once cannot give each other summaries.
    """
    groups: list[list[Vacancy]] = []
    group_of: dict[str, list[Vacancy]] = {}
    for vacancy in queue:
        group = next(
            (group_of[p.key] for p in found[vacancy.key] if p.key in group_of), None
        )
        if group is None:
            groups.append(group := [])
        group.append(vacancy)
        group_of[vacancy.key] = group
    return [vacancy for group in groups for vacancy in group]


def as_offered(
    batch: Sequence[Vacancy],
    found: Mapping[str, Sequence[Vacancy]],
    summaries: Mapping[str, str],
) -> dict[str, list[PossibleDuplicate]]:
    """What triage sees of the possible duplicates of each vacancy in the batch, by its key."""
    in_batch = {vacancy.key for vacancy in batch}

    def shown(possible: Vacancy) -> PossibleDuplicate:
        summary = summaries.get(possible.key)
        # Whole: companies begin every vacancy with the same text about themselves.
        is_text_needed = summary is None and possible.key not in in_batch
        return PossibleDuplicate(
            key=possible.key,
            source=possible.source,
            company=possible.company,
            title=possible.title,
            url=possible.url,
            location=possible.location,
            summary=summary,
            text=possible.text if is_text_needed else None,
        )

    return {
        vacancy.key: [shown(possible) for possible in found[vacancy.key]]
        for vacancy in batch
    }


def normalize_company(company: str) -> str:
    """Case, punctuation and the legal suffix do not matter: "Revolut" is "Revolut, Ltd."."""
    return LEGAL_SUFFIX.sub("", " ".join(words(company)))


def have_similar_titles(a: Vacancy, b: Vacancy) -> bool:
    """Whether any role of one vacancy is like a role of the other."""
    return any(
        are_similar(first, second)
        for first in a.roles or (a.title,)
        for second in b.roles or (b.title,)
    )


def are_similar(a: str, b: str) -> bool:
    """Nearly the same title, or one that narrows the other, as "Software Engineer, Payments" does."""
    first, second = (
        [word for word in words(title) if word not in LEVEL_WORDS] for title in (a, b)
    )
    if not first or not second:
        return False
    if set(first) <= set(second) or set(second) <= set(first):
        return True
    ratio = SequenceMatcher(None, "".join(first), "".join(second)).ratio()
    return ratio >= TITLE_SIMILARITY


def words(text: str) -> list[str]:
    """The text's words in lower case, without punctuation: "Sr. C++/C# Dev" is sr, c++, c# and dev."""
    return re.findall(r"[\w+#]+", text.casefold().replace(".", ""))
