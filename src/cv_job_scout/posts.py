"""Turns a parsed Telegram post into vacancies, each read from its original vacancy when the post links to one."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from cv_job_scout.models import Post, PostVacancy, Vacancy
from cv_job_scout.sources.adapters import SourceError
from cv_job_scout.sources.original_vacancy import OriginalVacancies
from cv_job_scout.sources.vacancy_links import VacancyLink, vacancy_link

# The mark of a link in the text the model gets.
LINK_MARK = re.compile(r"[ \t]*\[link \d+\]")


@dataclass
class ReadPost:
    vacancies: list[Vacancy] = field(default_factory=list)
    # Keys of the vacancies seen before, which were not read again.
    seen: list[str] = field(default_factory=list)
    unread_links: int = 0


def read_post(
    post: Post,
    parsed: Sequence[PostVacancy],
    originals: OriginalVacancies,
    is_seen: Callable[[str], bool],
) -> ReadPost:
    """`parsed` is what the model found in the post."""
    result = ReadPost()
    taken: set[str] = set()
    for number, found in enumerate(parsed, start=1):
        in_post = vacancy_of_post(post, number, found)
        link = post_link(post, found)
        key = originals.key(link) if link else None
        # A link that several roles share is the original vacancy of one of them at most.
        if link is None or key is None or key in taken:
            result.vacancies.append(in_post)
            continue
        taken.add(key)
        if is_seen(key):
            result.seen.append(key)
            continue
        try:
            original = originals.read(link)
        except SourceError:
            result.unread_links += 1
            result.vacancies.append(in_post)
            continue
        result.vacancies.append(
            merged(original, in_post)
            if original
            else in_post.model_copy(update={"key": key, "status": "closed"})
        )
    return result


def post_link(post: Post, found: PostVacancy) -> VacancyLink | None:
    return vacancy_link(post.links[found.link - 1].url) if found.link else None


def vacancy_of_post(post: Post, number: int, found: PostVacancy) -> Vacancy:
    """The vacancy as the post alone gives it."""
    salary = found.salary
    return Vacancy(
        key=f"{post.key}:{number}",
        source=post.source,
        url=post.links[found.link - 1].url if found.link else post.url,
        company=found.company.strip(),
        title=found.title.strip(),
        location=found.location,
        is_remote=found.is_remote,
        workplace_type=found.workplace_type,
        published_at=post.published_at,
        text=LINK_MARK.sub("", found.text).strip(),
        salary=salary if salary and (salary.min or salary.max) else None,
    )


def merged(original: Vacancy, in_post: Vacancy) -> Vacancy:
    """The original vacancy as the channel's, with what it does not say taken from the post."""
    return original.model_copy(
        update={
            "source": in_post.source,
            "company": original.company or in_post.company,
            "published_at": original.published_at or in_post.published_at,
            "text": original.text or in_post.text,
        }
    )
