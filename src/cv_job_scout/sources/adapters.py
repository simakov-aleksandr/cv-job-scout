"""Reads any source through its adapter: its raw answer in, vacancies out."""

from collections.abc import Callable

import httpx

from cv_job_scout.models import Vacancy
from cv_job_scout.sources import (
    ashby,
    bamboohr,
    breezy,
    freshteam,
    gem,
    greenhouse,
    lever,
    personio,
    recruitee,
    rippling,
    teamtailor,
    workable,
)
from cv_job_scout.sources.config import Board, BoardAdapter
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
# Boards that can be asked for one vacancy by its id, the last part of the vacancy's key.
VACANCY_READERS: dict[BoardAdapter, Callable[[httpx.Client, Board, str], Vacancy]] = {
    "greenhouse": greenhouse.fetch_vacancy,
    "lever": lever.fetch_vacancy,
    "workable": workable.fetch_vacancy,
}


class SourceError(Exception):
    """The source could not be read. The message is a short reason."""


def fetch(http: httpx.Client, board: Board, timeout: float) -> list[Vacancy]:
    """The board's current vacancies. Raises SourceError, whatever went wrong.

    A board that is not read in `timeout` seconds, with all the requests it takes, has timed out.
    """
    try:
        return BOARD_ADAPTERS[board.adapter](with_deadline(http, timeout), board)
    except (
        Exception
    ) as error:  # a broken board, whatever the cause, must not stop the run
        raise SourceError(failure_reason(error)) from error


def fetch_vacancy(http: httpx.Client, board: Board, vacancy_id: str) -> Vacancy | None:
    """One vacancy of a board in VACANCY_READERS, with the key the board's listing gives it; None if it is closed.

    Raises SourceError when the board could not be read.
    """
    read = VACANCY_READERS[board.adapter]
    try:
        return read(http, board, vacancy_id)
    except Exception as error:
        if (
            isinstance(error, httpx.HTTPStatusError)
            and error.response.status_code == httpx.codes.NOT_FOUND
        ):
            return None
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
