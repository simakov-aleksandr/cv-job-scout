"""Rippling job board API, undocumented: the board's list, then a request per vacancy for its description, date and pay."""

from typing import Any

import httpx

from cv_job_scout.models import Salary, SalaryPeriod, Vacancy
from cv_job_scout.sources.board_fields import (
    place_names,
    remote_among,
    required_description,
    stated_salary,
)
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import html_to_text, join_sections

BOARD_URL = "https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs"
SALARY_PERIODS: dict[str, SalaryPeriod] = {"MONTH": "month", "YEAR": "year"}


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    board_url = BOARD_URL.format(slug=board.slug)
    response = http.get(board_url)
    response.raise_for_status()
    # A vacancy open in several places is listed once per place, under one uuid.
    listings: dict[str, list[dict[str, Any]]] = {}
    for job in response.json():
        listings.setdefault(job["uuid"], []).append(job)
    return [
        normalize(board, jobs, fetch_details(http, f"{board_url}/{uuid}"))
        for uuid, jobs in listings.items()
    ]


def fetch_company(http: httpx.Client, board: Board) -> str | None:
    """The company is named only in a vacancy's own answer."""
    board_url = BOARD_URL.format(slug=board.slug)
    response = http.get(board_url)
    response.raise_for_status()
    jobs = response.json()
    if not jobs:
        return None
    return fetch_details(http, f"{board_url}/{jobs[0]['uuid']}").get("companyName")


def fetch_details(http: httpx.Client, url: str) -> dict[str, Any]:
    response = http.get(url)
    response.raise_for_status()
    return response.json()


def normalize(
    board: Board, listings: list[dict[str, Any]], details: dict[str, Any]
) -> Vacancy:
    """A vacancy from all its listings and the answer of its own request."""
    job = listings[0]
    # The parts, `company` and `role`, in the order the answer gives them.
    text = join_sections(
        html_to_text(part or "") for part in details["description"].values()
    )
    places = [
        label
        for listing in listings
        if (label := ((listing.get("workLocation") or {}).get("label") or "").strip())
    ]
    is_remote, workplace_type = remote_among(
        ["remote" in place.lower() for place in places]
    )
    return Vacancy(
        key=f"{board.name}:{job['uuid']}",
        source=board.name,
        url=job["url"],
        company=board.company,
        title=job["name"].strip(),
        location=place_names(places),
        is_remote=is_remote,
        workplace_type=workplace_type,
        published_at=details.get("createdOn"),
        text=required_description(text, job["uuid"]),
        salary=salary(details.get("payRangeDetails") or []),
    )


def salary(ranges: list[dict[str, Any]]) -> Salary | None:
    """One range over those of all the pay zones, if they share a currency and a period."""
    units = {(pay.get("currency"), pay.get("frequency")) for pay in ranges}
    if len(units) != 1:
        return None
    [(currency, frequency)] = units
    bottoms = [pay.get("rangeStart") or 0 for pay in ranges]
    tops = [pay.get("rangeEnd") or 0 for pay in ranges]
    return stated_salary(
        # A bound that some zone leaves open is open.
        min(bottoms) if all(bottoms) else None,
        max(tops) if all(tops) else None,
        currency,
        SALARY_PERIODS.get(frequency or ""),
    )
