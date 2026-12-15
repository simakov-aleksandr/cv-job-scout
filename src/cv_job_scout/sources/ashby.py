"""Ashby public job posting API: https://developers.ashbyhq.com/docs/public-job-posting-api"""

from typing import Any

import httpx

from cv_job_scout.models import Salary, SalaryPeriod, Vacancy
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import html_to_text

BOARD_URL = "https://api.ashbyhq.com/posting-api/job-board/{slug}"
SALARY_PERIODS: dict[str, SalaryPeriod] = {"1 MONTH": "month", "1 YEAR": "year"}


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    response = http.get(
        BOARD_URL.format(slug=board.slug), params={"includeCompensation": "true"}
    )
    response.raise_for_status()
    return [
        normalize(board, job)
        for job in response.json()["jobs"]
        if job.get("isListed", True)
    ]


def normalize(board: Board, job: dict[str, Any]) -> Vacancy:
    return Vacancy(
        key=f"{board.name}:{job['id']}",
        source=board.name,
        url=job["jobUrl"],
        company=board.company,
        title=job["title"],
        location=job.get("location"),
        is_remote=job.get("isRemote"),
        workplace_type=job.get("workplaceType"),
        published_at=job.get("publishedAt"),
        text=job.get("descriptionPlain")
        or html_to_text(job.get("descriptionHtml") or ""),
        salary=salary(job),
    )


def salary(job: dict[str, Any]) -> Salary | None:
    """The stated range, if it is monthly or yearly. Hourly rates and equity are left to the model."""
    components = (job.get("compensation") or {}).get("summaryComponents") or []
    for component in components:
        period = SALARY_PERIODS.get(component.get("interval"))
        currency = component.get("currencyCode")
        if component.get("compensationType") == "Salary" and period and currency:
            return Salary(
                min=component.get("minValue"),
                max=component.get("maxValue"),
                currency=currency,
                period=period,
            )
    return None
