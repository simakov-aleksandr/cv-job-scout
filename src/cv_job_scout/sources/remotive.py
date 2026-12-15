"""Remotive remote jobs API: https://github.com/remotive-com/remote-jobs-api

One request reads everything that matches `params`. Remotive asks for at most about four requests a day.
"""

from datetime import UTC, datetime
from typing import Any

import httpx

from cv_job_scout.models import Vacancy
from cv_job_scout.sources.config import Aggregator
from cv_job_scout.sources.html_text import html_to_text, join_sections

JOBS_URL = "https://remotive.com/api/remote-jobs"


def fetch(http: httpx.Client, aggregator: Aggregator) -> list[Vacancy]:
    response = http.get(JOBS_URL, params=aggregator.params)
    response.raise_for_status()
    return [normalize(aggregator, job) for job in response.json()["jobs"]]


def normalize(aggregator: Aggregator, job: dict[str, Any]) -> Vacancy:
    published_at = job.get("publication_date")
    return Vacancy(
        key=f"{aggregator.name}:{job['id']}",
        source=aggregator.name,
        url=job["url"],
        company=job["company_name"].strip(),
        title=job["title"].strip(),
        location=job.get("candidate_required_location") or None,
        is_remote=True,
        workplace_type="remote",
        # Dates are in UTC and do not say so.
        published_at=datetime.fromisoformat(published_at).replace(tzinfo=UTC)
        if published_at
        else None,
        text=text(job),
    )


def text(job: dict[str, Any]) -> str:
    """The job type, the salary and the description. The salary is free text, so it is left to the model."""
    facts = {"Job type": job.get("job_type"), "Salary": job.get("salary")}
    return join_sections(
        [
            "\n".join(f"{name}: {value}" for name, value in facts.items() if value),
            html_to_text(job.get("description") or ""),
        ]
    )
