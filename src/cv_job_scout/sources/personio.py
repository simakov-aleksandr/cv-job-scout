"""Personio careers site XML feed: the whole board at <slug>.jobs.personio.de/xml.

It says nothing of remote work beyond an office named "Remote".
"""

from xml.etree.ElementTree import Element

import httpx

from cv_job_scout.models import Salary, SalaryPeriod, Vacancy
from cv_job_scout.sources.board_fields import place_names, stated_salary
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import html_to_text, join_sections
from cv_job_scout.sources.xml_feed import child_text, parse_feed, required_text

BOARD_URL = "https://{slug}.jobs.personio.de/xml"
JOB_PAGE = "https://{slug}.jobs.personio.de/job/{id}"
SALARY_PERIODS: dict[str, SalaryPeriod] = {"monthly": "month", "yearly": "year"}


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    response = http.get(BOARD_URL.format(slug=board.slug), params={"language": "en"})
    response.raise_for_status()
    feed = parse_feed(response.content, "workzag-jobs")
    return [normalize(board, position) for position in feed.iter("position")]


def normalize(board: Board, position: Element) -> Vacancy:
    position_id = required_text(position, "id")
    offices = [
        office
        for element in (
            *position.findall("office"),
            *position.findall("additionalOffices/office"),
        )
        if (office := (element.text or "").strip())
    ]
    on_site = [office for office in offices if office.lower() != "remote"]
    is_remote = len(on_site) < len(offices)
    # Offices beside the "Remote" one: the candidate chooses.
    remote_type = "remote, onsite" if on_site else "remote"
    return Vacancy(
        key=f"{board.name}:{position_id}",
        source=board.name,
        url=JOB_PAGE.format(slug=board.slug, id=position_id),
        company=board.company,
        title=required_text(position, "name"),
        location=place_names(offices),
        is_remote=True if is_remote else None,
        workplace_type=remote_type if is_remote else None,
        published_at=child_text(position, "createdAt") or None,
        text=join_sections(
            section(description)
            for description in position.iterfind("jobDescriptions/jobDescription")
        ),
        salary=salary(position),
    )


def section(description: Element) -> str:
    body = html_to_text(child_text(description, "value"))
    return f"{child_text(description, 'name')}\n{body}" if body else ""


def salary(position: Element) -> Salary | None:
    stated = position.find("salaryInformation")
    if stated is None:
        return None
    return stated_salary(
        child_text(stated, "min"),
        child_text(stated, "max"),
        child_text(stated, "currencyCode"),
        SALARY_PERIODS.get(child_text(stated, "type")),
    )
