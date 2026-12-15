"""Himalayas remote jobs search API: https://himalayas.app/api

A page has at most 20 jobs and requests are rate limited, so a run reads only the first pages of the search.
"""

from datetime import UTC, datetime
from typing import Any

import httpx

from cv_job_scout.models import SalaryPeriod, Vacancy
from cv_job_scout.sources.board_fields import place_names, stated_salary
from cv_job_scout.sources.config import Aggregator
from cv_job_scout.sources.html_text import html_to_text, join_sections

SEARCH_URL = "https://himalayas.app/jobs/api/search"
COMPANIES_URL = "https://himalayas.app/companies/"
PAGE_SIZE = 20
MAX_PAGES = 3
# Every whole-hour offset from UTC that the API lists for a job open in all time zones.
WHOLE_HOURS = set(range(-11, 13))
SALARY_PERIODS: dict[str, SalaryPeriod] = {"monthly": "month", "annual": "year"}


def fetch(http: httpx.Client, aggregator: Aggregator) -> list[Vacancy]:
    jobs: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        response = http.get(SEARCH_URL, params={**aggregator.params, "page": page})
        response.raise_for_status()
        found = response.json()["jobs"]
        jobs += found
        if len(found) < PAGE_SIZE:
            break
    return [normalize(aggregator, job) for job in jobs]


def normalize(aggregator: Aggregator, job: dict[str, Any]) -> Vacancy:
    published_at = job.get("pubDate")
    return Vacancy(
        # The guid is the vacancy's page, /companies/<company>/jobs/<job>.
        key=f"{aggregator.name}:{job['guid'].removeprefix(COMPANIES_URL)}",
        source=aggregator.name,
        url=job["guid"],
        company=job["companyName"].strip(),
        title=job["title"].strip(),
        # No restrictions means anywhere.
        location=place_names(job.get("locationRestrictions") or []),
        is_remote=True,
        workplace_type="remote",
        published_at=datetime.fromtimestamp(published_at, UTC)
        if published_at
        else None,
        text=text(job),
        salary=stated_salary(
            job.get("minSalary"),
            job.get("maxSalary"),
            job.get("currency"),
            SALARY_PERIODS.get(job.get("salaryPeriod") or ""),
        ),
    )


def text(job: dict[str, Any]) -> str:
    """The facts that have no field in a vacancy, then the description."""
    facts = {
        "Employment type": job.get("employmentType"),
        "Salary": stated_pay(job),
        "Time zones": time_zones(job.get("timezoneRestrictions") or []),
    }
    return join_sections(
        [
            "\n".join(f"{name}: {value}" for name, value in facts.items() if value),
            html_to_text(job.get("description") or ""),
        ]
    )


def stated_pay(job: dict[str, Any]) -> str:
    """The pay as stated, in any period: hourly and weekly rates have no other place."""
    bounds = [
        f"{pay:g}" if pay < 1e6 else f"{pay:.0f}"
        for pay in (job.get("minSalary"), job.get("maxSalary"))
        if pay
    ]
    if not bounds:
        return ""
    words = (
        "-".join(dict.fromkeys(bounds)),
        job.get("currency"),
        job.get("salaryPeriod"),
    )
    return " ".join(word for word in words if word)


def time_zones(offsets: list[float]) -> str:
    """The time zones the job is open in. Empty when it is open in all of them."""
    if not offsets or set(offsets) >= WHOLE_HOURS:
        return ""
    return ", ".join(f"UTC{offset:+g}" for offset in offsets)
