"""Personio careers site XML feed: the whole board at <slug>.jobs.personio.de/xml.

It says nothing of remote work beyond an office named "Remote".
"""

from xml.etree.ElementTree import Element

import httpx

from cv_job_scout.models import Salary, SalaryPeriod, Vacancy
from cv_job_scout.sources.board_fields import place_names, remote_among, stated_salary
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
    is_remote, workplace_type = remote_among(
        [office.lower() == "remote" for office in offices]
    )
    return Vacancy(
        key=f"{board.name}:{position_id}",
        source=board.name,
        url=JOB_PAGE.format(slug=board.slug, id=position_id),
        company=board.company,
        title=required_text(position, "name"),
        location=place_names(offices),
        is_remote=is_remote,
        workplace_type=workplace_type,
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
