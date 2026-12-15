"""Freshteam careers widget, undocumented: the whole board at <slug>.freshteam.com/hire/widgets/jobs.json.

The key has the job's `unique_id`, the id in its page's address, not its numeric id.
"""

from typing import Any

import httpx

from cv_job_scout.models import Vacancy
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import html_to_text

BOARD_URL = "https://{slug}.freshteam.com/hire/widgets/jobs.json"


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    response = http.get(BOARD_URL.format(slug=board.slug))
    response.raise_for_status()
    answer = response.json()
    branches = {
        branch["id"]: branch.get("location") for branch in answer.get("branches") or []
    }
    return [normalize(board, job, branches) for job in answer["jobs"] if is_listed(job)]


def is_listed(job: dict[str, Any]) -> bool:
    """Not deleted and not hidden from the careers site. A job that does not say whether it is shown is shown."""
    return not job.get("deleted") and job.get("show_position_in_portal") is not False


def normalize(
    board: Board, job: dict[str, Any], branches: dict[int, str | None]
) -> Vacancy:
    is_remote = job.get("remote")
    return Vacancy(
        key=f"{board.name}:{job['unique_id']}",
        source=board.name,
        url=job["url"],
        company=board.company,
        title=job["title"].strip(),
        location=location(job, branches),
        is_remote=is_remote,
        # The widget does not tell hybrid from onsite.
        workplace_type="remote" if is_remote else None,
        published_at=job.get("created_at"),
        text=html_to_text(job.get("description") or ""),
    )


def location(job: dict[str, Any], branches: dict[int, str | None]) -> str | None:
    """The places a remote vacancy may be worked from, if it names them: its branch is only the office it belongs to."""
    preferred = (job.get("preferred_remote_job_locations") or "").strip() or None
    branch = branches.get(job.get("branch_id") or 0)
    return (preferred or branch) if job.get("remote") else (branch or preferred)
