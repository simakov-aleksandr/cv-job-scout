"""Lever postings API: https://github.com/lever/postings-api"""

from datetime import UTC, datetime
from typing import Any

import httpx

from cv_job_scout.models import SalaryPeriod, Vacancy, WorkplaceType
from cv_job_scout.sources.board_fields import stated_salary
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import html_to_text, join_sections

POSTINGS_URL = "https://api.lever.co/v0/postings/{slug}"
EU_POSTINGS_URL = "https://api.eu.lever.co/v0/postings/{slug}"
# The API answers "onsite", its documentation says "on-site". The other value is "unspecified".
WORKPLACE_TYPES: dict[str, WorkplaceType] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "onsite": "onsite",
    "on-site": "onsite",
}
SALARY_PERIODS: dict[str, SalaryPeriod] = {
    "per-month-salary": "month",
    "per-year-salary": "year",
}


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    response = http.get(postings_url(board), params={"mode": "json"})
    response.raise_for_status()
    return [normalize(board, posting) for posting in response.json()]


def fetch_vacancy(http: httpx.Client, board: Board, vacancy_id: str) -> Vacancy:
    response = http.get(f"{postings_url(board)}/{vacancy_id}")
    response.raise_for_status()
    return normalize(board, response.json())


def postings_url(board: Board) -> str:
    return (EU_POSTINGS_URL if board.eu else POSTINGS_URL).format(slug=board.slug)


def normalize(board: Board, posting: dict[str, Any]) -> Vacancy:
    workplace_type = WORKPLACE_TYPES.get(posting.get("workplaceType") or "")
    # Milliseconds.
    created_at = posting.get("createdAt")
    salary = posting.get("salaryRange") or {}
    return Vacancy(
        key=f"{board.name}:{posting['id']}",
        source=board.name,
        url=posting["hostedUrl"],
        company=board.company,
        title=posting["text"].strip(),
        location=(posting.get("categories") or {}).get("location"),
        is_remote=workplace_type == "remote" if workplace_type else None,
        workplace_type=workplace_type,
        published_at=datetime.fromtimestamp(created_at / 1000, UTC)
        if created_at
        else None,
        text=text(posting),
        salary=stated_salary(
            salary.get("min"),
            salary.get("max"),
            salary.get("currency"),
            SALARY_PERIODS.get(salary.get("interval") or ""),
        ),
    )


def text(posting: dict[str, Any]) -> str:
    """The description, the titled lists (responsibilities, requirements), the closing section and the note on the salary.

    Read from the HTML fields: the plain ones glue words across inline tags ("engineersand").
    """
    return join_sections(
        [
            html_to_text(posting.get("description") or ""),
            *(
                f"{section['text']}\n{html_to_text(section['content'])}"
                for section in posting.get("lists") or []
            ),
            html_to_text(posting.get("additional") or ""),
            html_to_text(posting.get("salaryDescription") or ""),
        ]
    )
