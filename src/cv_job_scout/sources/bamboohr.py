"""BambooHR careers site API, undocumented: the board's list, then a request per vacancy for its description and date."""

from datetime import UTC, datetime
from typing import Any

import httpx

from cv_job_scout.models import Vacancy, WorkplaceType
from cv_job_scout.sources.board_fields import place_name, required_description
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import html_to_text, join_sections

BOARD_URL = "https://{slug}.bamboohr.com/careers/list"
COMPANY_URL = "https://{slug}.bamboohr.com/careers/company-info"
# The vacancy's page. Its data is at <page>/detail.
JOB_PAGE = "https://{slug}.bamboohr.com/careers/{id}"
# `locationType`. No other values were seen on live boards.
WORKPLACE_TYPES: dict[str, WorkplaceType] = {"0": "onsite", "1": "remote"}


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    response = http.get(BOARD_URL.format(slug=board.slug))
    response.raise_for_status()
    return [
        normalize(board, opening, fetch_details(http, job_page(board, opening)))
        for opening in response.json()["result"]
    ]


def fetch_company(http: httpx.Client, board: Board) -> str | None:
    response = http.get(COMPANY_URL.format(slug=board.slug))
    response.raise_for_status()
    return response.json()["result"].get("name")


def fetch_details(http: httpx.Client, page: str) -> dict[str, Any]:
    response = http.get(f"{page}/detail")
    response.raise_for_status()
    return response.json()["result"]["jobOpening"]


def job_page(board: Board, opening: dict[str, Any]) -> str:
    return JOB_PAGE.format(slug=board.slug, id=opening["id"])


def normalize(
    board: Board, opening: dict[str, Any], details: dict[str, Any]
) -> Vacancy:
    """A vacancy from its place in the list and the answer of its own request."""
    description = required_description(
        html_to_text(details["description"] or ""), opening["id"]
    )
    workplace_type = WORKPLACE_TYPES.get(opening.get("locationType") or "")
    # Null on most boards, which tell remote work by `locationType` alone.
    is_remote = opening.get("isRemote")
    if is_remote is None and workplace_type:
        is_remote = workplace_type == "remote"
    # A date without a time.
    posted_on = details.get("datePosted")
    # Free text, such as "55-70k".
    pay = details.get("compensation")
    return Vacancy(
        key=f"{board.name}:{opening['id']}",
        source=board.name,
        url=job_page(board, opening),
        company=board.company,
        title=opening["jobOpeningName"].strip(),
        location=location(opening.get("atsLocation") or {})
        or location(opening.get("location") or {}),
        is_remote=is_remote,
        workplace_type=workplace_type,
        published_at=datetime.fromisoformat(posted_on).replace(tzinfo=UTC)
        if posted_on
        else None,
        text=join_sections([description, f"Compensation: {pay}" if pay else ""]),
    )


def location(place: dict[str, Any]) -> str | None:
    return place_name(
        place.get("city"),
        place.get("state") or place.get("province"),
        place.get("country"),
    )
