"""Reads any source through its adapter: its raw answer in, vacancies out."""

from collections.abc import Callable

import httpx

from cv_job_scout.models import Vacancy
from cv_job_scout.sources import ashby
from cv_job_scout.sources.config import Board, BoardAdapter

BOARD_ADAPTERS: dict[BoardAdapter, Callable[[httpx.Client, Board], list[Vacancy]]] = {
    "ashby": ashby.fetch,
}


class SourceError(Exception):
    """The source could not be read. The message is a short reason."""


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    """The board's current vacancies. Raises SourceError, whatever went wrong."""
    try:
        return BOARD_ADAPTERS[board.adapter](http, board)
    except (
        Exception
    ) as error:  # a broken board, whatever the cause, must not stop the run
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
