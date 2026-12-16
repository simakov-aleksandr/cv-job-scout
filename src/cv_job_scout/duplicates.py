"""Possible duplicates: the same company and a similar title. Triage makes the final call."""

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from difflib import SequenceMatcher

from cv_job_scout.models import PossibleDuplicate, Vacancy

LEGAL_SUFFIX = re.compile(
    r" (ltd|limited|inc|incorporated|llc|gmbh|plc|ag|bv|nv|oy|ab|sa|srl|sl|corp|corporation|co|kft|sro|as|ou"
    r"|sp z oo|pte)$"
)
# Titles at least this alike, spaces aside, are similar: "Full Stack" is "Fullstack".
TITLE_SIMILARITY = 0.85
# One source may leave the level out, and it says nothing about the role.
LEVEL_WORDS = {"senior", "sr", "middle", "mid"}
# How much of its text stands for a vacancy that has no summary yet.
TEXT_LIMIT = 1500


def find_possible_duplicates(
    candidates: Sequence[Vacancy],
    judged: Sequence[Vacancy],
    summaries: Mapping[str, str],
) -> dict[str, list[PossibleDuplicate]]:
    """By the key of each candidate, the vacancies it may repeat: judged ones and the candidates before it.

    A candidate is never offered a later one, so two copies in one run cannot drop each other. `summaries` are
    triage's, by the key of a judged vacancy.
    """
    earlier: defaultdict[str, list[tuple[Vacancy, PossibleDuplicate]]] = defaultdict(
        list
    )
    for vacancy in judged:
        earlier[normalize_company(vacancy.company)].append(
            (vacancy, as_possible_duplicate(vacancy, summaries[vacancy.key]))
        )
    found: dict[str, list[PossibleDuplicate]] = {}
    for candidate in candidates:
        company = normalize_company(candidate.company)
        # Without a company there is no telling whose role it is.
        same_company = earlier[company] if company else []
        found[candidate.key] = [
            shown
            for vacancy, shown in same_company
            if have_similar_titles(vacancy, candidate)
        ]
        same_company.append((candidate, as_possible_duplicate(candidate, None)))
    return found


def as_possible_duplicate(vacancy: Vacancy, summary: str | None) -> PossibleDuplicate:
    return PossibleDuplicate(
        key=vacancy.key,
        source=vacancy.source,
        company=vacancy.company,
        title=vacancy.title,
        url=vacancy.url,
        location=vacancy.location,
        summary=summary,
        text=vacancy.text[:TEXT_LIMIT] if summary is None else None,
    )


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
