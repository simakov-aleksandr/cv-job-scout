"""Reads any source through its adapter: its raw answer in, vacancies out."""

from collections.abc import Callable, Generator
from contextlib import contextmanager

import httpx

from cv_job_scout.models import Post, Vacancy
from cv_job_scout.sources import (
    ashby,
    bamboohr,
    breezy,
    freshteam,
    gem,
    greenhouse,
    himalayas,
    hn,
    job_posting,
    lever,
    personio,
    recruitee,
    remotive,
    rippling,
    teamtailor,
    telegram_channel,
    workable,
)
from cv_job_scout.sources.config import (
    Aggregator,
    AggregatorAdapter,
    Board,
    BoardAdapter,
    TelegramChannel,
    VacancySource,
)
from cv_job_scout.sources.deadline import with_deadline

BOARD_ADAPTERS: dict[BoardAdapter, Callable[[httpx.Client, Board], list[Vacancy]]] = {
    "ashby": ashby.fetch,
    "greenhouse": greenhouse.fetch,
    "lever": lever.fetch,
    "workable": workable.fetch,
    "recruitee": recruitee.fetch,
    "teamtailor": teamtailor.fetch,
    "personio": personio.fetch,
    "rippling": rippling.fetch,
    "freshteam": freshteam.fetch,
    "bamboohr": bamboohr.fetch,
    "breezy": breezy.fetch,
    "gem": gem.fetch,
}
AGGREGATOR_ADAPTERS: dict[
    AggregatorAdapter, Callable[[httpx.Client, Aggregator], list[Vacancy]]
] = {
    "hn": hn.fetch,
    "remotive": remotive.fetch,
    "himalayas": himalayas.fetch,
}
# Boards that can be asked for one vacancy by its id, the last part of the vacancy's key.
VACANCY_READERS: dict[BoardAdapter, Callable[[httpx.Client, Board, str], Vacancy]] = {
    "greenhouse": greenhouse.fetch_vacancy,
    "lever": lever.fetch_vacancy,
    "workable": workable.fetch_vacancy,
}
# Boards whose API names the company.
COMPANY_READERS: dict[BoardAdapter, Callable[[httpx.Client, Board], str | None]] = {
    "greenhouse": greenhouse.fetch_company,
    "workable": workable.fetch_company,
    "recruitee": recruitee.fetch_company,
    "teamtailor": teamtailor.fetch_company,
    "rippling": rippling.fetch_company,
    "bamboohr": bamboohr.fetch_company,
    "breezy": breezy.fetch_company,
}


class SourceError(Exception):
    """The source could not be read. The message is a short reason."""


def fetch(http: httpx.Client, source: VacancySource, timeout: float) -> list[Vacancy]:
    """The source's current vacancies. Raises SourceError, whatever went wrong.

    A source that is not read in `timeout` seconds, with all the requests it takes, has timed out.
    """
    limited = with_deadline(http, timeout)
    try:
        if isinstance(source, Aggregator):
            return AGGREGATOR_ADAPTERS[source.adapter](limited, source)
        return BOARD_ADAPTERS[source.adapter](limited, source)
    except (
        Exception
    ) as error:  # a broken source, whatever the cause, must not stop the run
        raise SourceError(failure_reason(error)) from error


def fetch_posts(
    http: httpx.Client, channel: TelegramChannel, timeout: float
) -> list[Post]:
    """The channel's latest posts, oldest first. Raises SourceError."""
    with any_failure_as_source_error():
        return telegram_channel.fetch(with_deadline(http, timeout), channel)


def fetch_page(http: httpx.Client, url: str, key: str, timeout: float) -> Vacancy:
    """The vacancy that a web page describes in its JSON-LD. Raises SourceError."""
    with any_failure_as_source_error():
        response = with_deadline(http, timeout).get(url, follow_redirects=True)
        response.raise_for_status()
        return job_posting.read_page(response.text, key, url)


def fetch_with_unlisted(
    http: httpx.Client, board: Board, timeout: float
) -> list[Vacancy]:
    """The vacancies of an Ashby board, the ones that open only by a link too; none if there is no such board.

    Raises SourceError.
    """
    limited = with_deadline(http, timeout)
    return none_if_not_found(lambda: ashby.fetch_with_unlisted(limited, board)) or []


def fetch_vacancy(
    http: httpx.Client, board: Board, vacancy_id: str, timeout: float
) -> Vacancy | None:
    """One vacancy of a board in VACANCY_READERS, with the key the board's listing gives it; None if it is closed.

    Raises SourceError when the board could not be read.
    """
    read = VACANCY_READERS[board.adapter]
    limited = with_deadline(http, timeout)
    return none_if_not_found(lambda: read(limited, board, vacancy_id))


def none_if_not_found[Answer](read: Callable[[], Answer]) -> Answer | None:
    """What was read, or None for a 404. Raises SourceError for any other failure."""
    try:
        return read()
    except Exception as error:
        if (
            isinstance(error, httpx.HTTPStatusError)
            and error.response.status_code == httpx.codes.NOT_FOUND
        ):
            return None
        raise SourceError(failure_reason(error)) from error


def fetch_company(http: httpx.Client, board: Board, timeout: float) -> str | None:
    """The company's name as the board's API gives it, None if it does not. Raises SourceError."""
    read = COMPANY_READERS.get(board.adapter)
    if read is None:
        return None
    with any_failure_as_source_error():
        return (read(with_deadline(http, timeout), board) or "").strip() or None


def fetch_recruitee_slug(http: httpx.Client, host: str, timeout: float) -> str:
    """The slug of a Recruitee careers site on the company's own domain. Raises SourceError."""
    with any_failure_as_source_error():
        return recruitee.fetch_slug(with_deadline(http, timeout), host)


@contextmanager
def any_failure_as_source_error() -> Generator[None]:
    try:
        yield
    except Exception as error:
        raise SourceError(failure_reason(error)) from error


def failure_reason(error: Exception) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code}"
    if isinstance(error, httpx.TimeoutException):
        return "timed out"
    if isinstance(error, httpx.HTTPError):
        return f"network error: {type(error).__name__}"
    first_line = next(iter(str(error).splitlines()), "")
    return f"unexpected answer: {type(error).__name__}: {first_line}"
