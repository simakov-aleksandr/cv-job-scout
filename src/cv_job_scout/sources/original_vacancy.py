"""Reads the original vacancies that posts link to: through the board's adapter, or by the page's JSON-LD."""

from collections.abc import Sequence

import httpx

from cv_job_scout.models import Vacancy
from cv_job_scout.sources import adapters
from cv_job_scout.sources.board_links import BoardLink, company_of_slug
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.vacancy_links import BoardVacancy, VacancyLink


class OriginalVacancies:
    """The links of one run. An Ashby board is read whole, once for all the links to it.

    `boards` are the candidate's own: a vacancy on one of them gets the key the board's listing gives it.
    """

    def __init__(
        self, http: httpx.Client, boards: Sequence[Board], timeout: float
    ) -> None:
        self._http = http
        self._boards = {board.name.lower(): board for board in boards}
        self._timeout = timeout
        self._ashby: dict[str, dict[str, Vacancy] | adapters.SourceError] = {}

    def key(self, link: VacancyLink) -> str:
        """The vacancy's key, known before it is read."""
        if link.board is None:
            return link.page_key
        return f"{self._board(link.board).name}:{link.board.id}"

    def read(self, link: VacancyLink) -> Vacancy | None:
        """The vacancy, or None if its board no longer has it. Raises SourceError when the link cannot be read.

        The company is empty when neither the page nor the candidate's sources name it.
        """
        if link.board is None:
            return adapters.fetch_page(
                self._http, link.url, link.page_key, self._timeout
            )
        board = self._board(link.board)
        if board.adapter == "ashby":
            vacancy = self._ashby_board(board).get(self.key(link))
        else:
            vacancy = adapters.fetch_vacancy(
                self._http, board, link.board.id, self._timeout
            )
        if vacancy and board.name.lower() not in self._boards:
            # Only a guess by the slug.
            return vacancy.model_copy(update={"company": ""})
        return vacancy

    def _board(self, vacancy: BoardVacancy) -> Board:
        link = BoardLink(vacancy.adapter, vacancy.slug, vacancy.eu)
        board = Board(
            adapter=link.adapter,
            slug=link.slug,
            eu=link.eu,
            company=company_of_slug(link),
        )
        return self._boards.get(board.name.lower(), board)

    def _ashby_board(self, board: Board) -> dict[str, Vacancy]:
        if board.name not in self._ashby:
            try:
                self._ashby[board.name] = {
                    vacancy.key: vacancy
                    for vacancy in adapters.fetch_with_unlisted(
                        self._http, board, self._timeout
                    )
                }
            except adapters.SourceError as error:
                self._ashby[board.name] = error
        answer = self._ashby[board.name]
        if isinstance(answer, adapters.SourceError):
            raise answer
        return answer
