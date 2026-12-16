"""Greenhouse job board API: https://developers.greenhouse.io/job-board.html

Boards on job-boards.eu.greenhouse.io are served by the same API.
"""

import html
from typing import Any

import httpx

from cv_job_scout.models import Vacancy
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import html_to_text

COMPANY_URL = "https://boards-api.greenhouse.io/v1/boards/{slug}"
BOARD_URL = f"{COMPANY_URL}/jobs"


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    response = http.get(BOARD_URL.format(slug=board.slug), params={"content": "true"})
    response.raise_for_status()
    return [normalize(board, job) for job in response.json()["jobs"]]


def fetch_vacancy(http: httpx.Client, board: Board, vacancy_id: str) -> Vacancy:
    response = http.get(f"{BOARD_URL.format(slug=board.slug)}/{vacancy_id}")
    response.raise_for_status()
    return normalize(board, response.json())


def fetch_company(http: httpx.Client, board: Board) -> str | None:
    response = http.get(COMPANY_URL.format(slug=board.slug))
    response.raise_for_status()
    return response.json().get("name")


def normalize(board: Board, job: dict[str, Any]) -> Vacancy:
    """Pay ranges have no period in the API, so they are left to the model: the description has them too."""
    location = (job.get("location") or {}).get("name") or ""
    return Vacancy(
        key=f"{board.name}:{job['id']}",
        source=board.name,
        url=job["absolute_url"],
        company=board.company,
        title=job["title"].strip(),
        location=location.strip() or None,
        published_at=job.get("first_published") or job.get("updated_at"),
        # The description is HTML with its tags escaped as entities.
        text=html_to_text(html.unescape(job.get("content") or "")),
    )
