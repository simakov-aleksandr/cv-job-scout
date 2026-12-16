"""Turns a parsed Telegram post into vacancies, each read from its original vacancy when the post links to one."""

import re
from collections.abc import Callable, Sequence

from cv_job_scout.models import Post, PostOutcome, PostVacancy, Vacancy, VacancyStatus
from cv_job_scout.sources.adapters import SourceError
from cv_job_scout.sources.original_vacancy import OriginalVacancies
from cv_job_scout.sources.vacancy_links import VacancyLink, vacancy_link

# The mark of a link in the text the model gets.
LINK_MARK = re.compile(r"[ \t]*\[link \d+\]")


# A vacancy with one of these may be triaged again if it has changed, so its link is read again.
DROPPED: frozenset[VacancyStatus] = frozenset({"filtered", "triaged_out", "duplicate"})


def read_links(
    post: Post,
    parsed: Sequence[PostVacancy],
    original_vacancies: OriginalVacancies,
    find_stored: Callable[[str], Vacancy | None],
) -> PostOutcome:
    """`parsed` is what the model found in the post. `find_stored` gives the vacancy known by a key."""
    vacancies: list[Vacancy] = []
    seen: list[str] = []
    unread_links = 0
    taken: set[str] = set()
    for number, found in enumerate(parsed, start=1):
        in_post = vacancy_of_post(post, number, found)
        link = post_link(post, found)
        key = original_vacancies.key(link) if link else None
        # A link that several roles share is the original vacancy of one of them at most.
        if link is None or key is None or key in taken:
            vacancies.append(in_post)
            continue
        taken.add(key)
        stored = find_stored(key)
        if stored and stored.status not in DROPPED:
            seen.append(key)
            continue
        try:
            original_vacancy = original_vacancies.read(link)
        except SourceError:
            unread_links += 1
            if stored:
                seen.append(key)
            else:
                vacancies.append(in_post)
            continue
        if original_vacancy:
            vacancies.append(completed(original_vacancy, in_post, stored))
        else:
            vacancies.append(
                in_post.model_copy(update={"key": key, "status": "closed"})
            )
    return PostOutcome(vacancies=vacancies, seen=seen, unread_links=unread_links)


def post_link(post: Post, found: PostVacancy) -> VacancyLink | None:
    return vacancy_link(post.links[found.link - 1].url) if found.link else None


def vacancy_of_post(post: Post, number: int, found: PostVacancy) -> Vacancy:
    """The vacancy as the post alone gives it."""
    salary = found.salary
    return Vacancy(
        key=f"{post.key}:{number}",
        source=post.source,
        url=post.links[found.link - 1].url if found.link else post.url,
        company=found.company,
        title=found.title,
        location=found.location,
        is_remote=found.is_remote,
        workplace_type=found.workplace_type,
        published_at=post.published_at,
        text=LINK_MARK.sub("", found.text).strip(),
        salary=salary if salary and (salary.min or salary.max) else None,
    )


def completed(
    original_vacancy: Vacancy, in_post: Vacancy, stored: Vacancy | None
) -> Vacancy:
    """The original vacancy as the channel's, with what it does not say taken from the post.

    For a vacancy already stored it stays as it was: another post that words it differently is no change.
    """
    known = stored or in_post
    return original_vacancy.model_copy(
        update={
            "source": in_post.source,
            "company": original_vacancy.company or known.company,
            "published_at": original_vacancy.published_at or known.published_at,
            "text": original_vacancy.text or known.text,
        }
    )
