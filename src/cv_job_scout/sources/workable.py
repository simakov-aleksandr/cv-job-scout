"""Workable's public API, undocumented: the whole board from the widget endpoint, one vacancy from v2.

The two name their fields differently, and only v2 tells hybrid from onsite and gives the salary.
"""

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

import httpx

from cv_job_scout.models import SalaryPeriod, Vacancy, WorkplaceType
from cv_job_scout.sources.board_fields import place_name, place_names, stated_salary
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import html_to_text, join_sections

BOARD_URL = "https://apply.workable.com/api/v1/widget/accounts/{slug}"
JOB_URL = "https://apply.workable.com/api/v2/accounts/{slug}/jobs/{shortcode}"
# The vacancy's page, which v2 does not give.
JOB_PAGE = "https://apply.workable.com/{slug}/j/{shortcode}/"
WORKPLACE_TYPES: dict[str, WorkplaceType] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "on_site": "onsite",
}
SALARY_PERIODS: dict[str, SalaryPeriod] = {"month": "month", "year": "year"}


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    response = http.get(BOARD_URL.format(slug=board.slug), params={"details": "true"})
    response.raise_for_status()
    # A vacancy open in several countries is listed once per country, under one shortcode.
    listings: dict[str, list[dict[str, Any]]] = {}
    for job in response.json()["jobs"]:
        listings.setdefault(job["shortcode"], []).append(job)
    return [normalize(board, jobs) for jobs in listings.values()]


def fetch_company(http: httpx.Client, board: Board) -> str | None:
    response = http.get(BOARD_URL.format(slug=board.slug), params={"details": "true"})
    response.raise_for_status()
    return response.json().get("name")


def normalize(board: Board, listings: list[dict[str, Any]]) -> Vacancy:
    """A vacancy of the widget's answer, from all its listings."""
    job = listings[0]
    is_remote = job.get("telecommuting")
    # A date without a time.
    published_on = job.get("published_on")
    return Vacancy(
        key=f"{board.name}:{job['shortcode']}",
        source=board.name,
        url=job["url"],
        company=board.company,
        title=job["title"].strip(),
        location=location(
            place for listing in listings for place in listed_places(listing)
        ),
        is_remote=is_remote,
        workplace_type="remote" if is_remote else None,
        published_at=datetime.fromisoformat(published_on).replace(tzinfo=UTC)
        if published_on
        else None,
        text=html_to_text(job.get("description") or ""),
    )


def listed_places(job: dict[str, Any]) -> list[dict[str, Any]]:
    return job.get("locations") or [
        {
            "city": job.get("city"),
            "region": job.get("state"),
            "country": job.get("country"),
        }
    ]


def fetch_vacancy(http: httpx.Client, board: Board, vacancy_id: str) -> Vacancy:
    response = http.get(JOB_URL.format(slug=board.slug, shortcode=vacancy_id))
    response.raise_for_status()
    return normalize_vacancy(board, response.json())


def normalize_vacancy(board: Board, job: dict[str, Any]) -> Vacancy:
    return Vacancy(
        key=f"{board.name}:{job['shortcode']}",
        source=board.name,
        url=JOB_PAGE.format(slug=board.slug, shortcode=job["shortcode"]),
        company=board.company,
        title=job["title"].strip(),
        location=location(job.get("locations") or [job.get("location") or {}]),
        is_remote=job.get("remote"),
        workplace_type=WORKPLACE_TYPES.get(job.get("workplace") or ""),
        published_at=job.get("published"),
        text=join_sections(
            html_to_text(job.get(field) or "")
            for field in ("description", "requirements", "benefits")
        ),
        salary=stated_salary(
            job.get("salary_from"),
            job.get("salary_to"),
            job.get("salary_currency_iso_code"),
            SALARY_PERIODS.get(job.get("salary_frequency") or ""),
        ),
    )


def location(places: Iterable[dict[str, Any]]) -> str | None:
    """The places the vacancy's page shows."""
    return place_names(
        place_name(place.get("city"), place.get("region"), place.get("country"))
        for place in places
        if not place.get("hidden")
    )
