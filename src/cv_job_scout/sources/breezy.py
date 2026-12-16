"""Breezy careers site, undocumented: the board's list at <slug>.breezy.hr/json, then each vacancy's page for its text.

The text is in the page's JSON-LD JobPosting. Some pages have none: theirs is taken from the description block.
"""

import json
import re
from typing import Any

import httpx

from cv_job_scout.models import Salary, SalaryPeriod, Vacancy, WorkplaceType
from cv_job_scout.sources.board_fields import (
    place_names,
    required_description,
    stated_salary,
)
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import (
    html_to_text,
    join_sections,
    text_of_class,
)

BOARD_URL = "https://{slug}.breezy.hr/json"
LD_JSON = re.compile(
    r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)
# `remote_details.value` of a place marked remote, which hybrid places are too.
REMOTE_TYPES: dict[str, WorkplaceType] = {
    "remote": "remote",
    "remote-location": "remote",
    "hybrid": "hybrid",
}
SALARY_PERIODS: dict[str, SalaryPeriod] = {"MONTH": "month", "YEAR": "year"}


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    response = http.get(BOARD_URL.format(slug=board.slug))
    response.raise_for_status()
    return [
        normalize(board, job, fetch_page(http, job["url"])) for job in response.json()
    ]


def fetch_company(http: httpx.Client, board: Board) -> str | None:
    response = http.get(BOARD_URL.format(slug=board.slug))
    response.raise_for_status()
    jobs = response.json()
    return jobs[0]["company"].get("name") if jobs else None


def fetch_page(http: httpx.Client, url: str) -> str:
    response = http.get(url)
    response.raise_for_status()
    return response.text


def normalize(board: Board, job: dict[str, Any], page: str) -> Vacancy:
    """A vacancy from its place in the list and its page."""
    posting = job_posting(page)
    description = required_description(
        html_to_text(posting.get("description") or "")
        if posting
        else text_of_class(page, "description"),
        job["id"],
    )
    places = job.get("locations") or [job.get("location") or {}]
    types = [workplace_type(place) for place in places]
    is_remote = True if "remote" in types else None
    offered = None
    # With a place of an unknown type there is no telling what else the vacancy offers.
    if None not in types:
        is_remote = "remote" in types
        # Places of different types: the candidate chooses.
        offered = ", ".join(dict.fromkeys(filter(None, types)))
    # For example "$45,000 / year".
    pay = job.get("salary")
    return Vacancy(
        key=f"{board.name}:{job['id']}",
        source=board.name,
        url=job["url"],
        company=board.company,
        title=job["name"].strip(),
        location=location(places),
        is_remote=is_remote,
        workplace_type=offered,
        published_at=job.get("published_date"),
        text=join_sections([description, f"Salary: {pay}" if pay else ""]),
        salary=salary((posting or {}).get("baseSalary") or {}),
    )


def job_posting(page: str) -> dict[str, Any] | None:
    for script in LD_JSON.findall(page):
        data = json.loads(script)
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    return None


def workplace_type(place: dict[str, Any]) -> WorkplaceType | None:
    if not place.get("is_remote"):
        return "onsite"
    return REMOTE_TYPES.get((place.get("remote_details") or {}).get("value") or "")


def location(places: list[dict[str, Any]]) -> str | None:
    """The places' names, then how far the remote ones reach: "Serbia (Fully remote, within chosen location(s))"."""
    names = place_names((place.get("name") or "").strip() for place in places)
    reach = place_names(
        place["remote_details"].get("label")
        for place in places
        if workplace_type(place) == "remote"
    )
    return f"{names} ({reach})" if names and reach else names


def salary(stated: dict[str, Any]) -> Salary | None:
    amount = stated.get("value") or {}
    return stated_salary(
        amount.get("minValue"),
        amount.get("maxValue"),
        stated.get("currency"),
        SALARY_PERIODS.get(amount.get("unitText") or ""),
    )
