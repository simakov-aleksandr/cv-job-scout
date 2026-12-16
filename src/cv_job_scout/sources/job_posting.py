"""A vacancy's page read by its JSON-LD `JobPosting`: https://schema.org/JobPosting

Sites fill it in loosely: one value or a list of them, a name or an object that has one.
"""

import html
import json
import re
from collections.abc import Iterator
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any

from cv_job_scout.models import Salary, SalaryPeriod, Vacancy
from cv_job_scout.sources.board_fields import place_name, place_names, stated_salary
from cv_job_scout.sources.html_text import html_to_text

LD_JSON = re.compile(
    r"""<script[^>]*type=["']?application/ld\+json["']?[^>]*>(.*?)</script>""",
    re.DOTALL | re.IGNORECASE,
)
SALARY_PERIODS: dict[str, SalaryPeriod] = {"MONTH": "month", "YEAR": "year"}


def job_postings(page: str) -> list[dict[str, Any]]:
    """Every JobPosting of the page. Blocks that are not valid JSON are skipped."""
    found: list[dict[str, Any]] = []
    for script in LD_JSON.findall(page):
        with suppress(ValueError):
            # Not strict: descriptions often have raw line breaks.
            found.extend(postings_in(json.loads(script, strict=False)))
    return found


def postings_in(data: object) -> Iterator[dict[str, Any]]:
    for item in as_list(data):
        if isinstance(item, dict):
            if "JobPosting" in as_list(item.get("@type")):
                yield item
            yield from postings_in(item.get("@graph"))


def read_page(page: str, key: str, url: str) -> Vacancy:
    """The page's vacancy, its `source` empty. Raises ValueError if the page does not describe exactly one."""
    postings = {
        name_of(posting.get("title")): posting for posting in job_postings(page)
    }
    if len(postings) != 1:
        raise ValueError(f"{len(postings) or 'no'} vacancies in the page's JSON-LD")
    [(title, posting)] = postings.items()
    text = description(posting)
    if not title or not text:
        raise ValueError("the page's JSON-LD has no title or no description")
    is_remote = "TELECOMMUTE" in as_list(posting.get("jobLocationType")) or None
    return Vacancy(
        key=key,
        source="",
        url=url,
        company=name_of(posting.get("hiringOrganization")) or "",
        title=title,
        location=location(posting),
        is_remote=is_remote,
        workplace_type="remote" if is_remote else None,
        published_at=date_posted(posting),
        text=text,
        salary=salary(posting),
    )


def description(posting: dict[str, Any]) -> str:
    stated = str(posting.get("description") or "")
    # Some sites escape the description's tags as entities.
    return html_to_text(stated if "<" in stated else html.unescape(stated))


def location(posting: dict[str, Any]) -> str | None:
    """Where the vacancy is, then where a remote one hires."""
    places = [
        address_name(place.get("address")) or name_of(place)
        if isinstance(place, dict)
        else name_of(place)
        for place in as_list(posting.get("jobLocation"))
    ]
    regions = [
        name_of(region)
        for region in as_list(posting.get("applicantLocationRequirements"))
    ]
    return place_names([*places, *regions])


def address_name(address: object) -> str | None:
    if not isinstance(address, dict):
        return name_of(address)
    return place_name(
        name_of(address.get("addressLocality")),
        name_of(address.get("addressRegion")),
        name_of(address.get("addressCountry")),
    )


def date_posted(posting: dict[str, Any]) -> datetime | None:
    try:
        stated = datetime.fromisoformat(str(posting.get("datePosted") or ""))
    except ValueError:
        return None
    return stated if stated.tzinfo else stated.replace(tzinfo=UTC)


def salary(posting: dict[str, Any]) -> Salary | None:
    stated = posting.get("baseSalary")
    if not isinstance(stated, dict):
        return None
    amount = stated.get("value")
    if not isinstance(amount, dict):
        return None
    exact = amount.get("value")
    try:
        return stated_salary(
            amount.get("minValue") or exact,
            amount.get("maxValue") or exact,
            stated.get("currency"),
            SALARY_PERIODS.get(str(amount.get("unitText") or "").upper()),
        )
    except TypeError, ValueError:
        # Words instead of a number.
        return None


def name_of(value: object) -> str | None:
    """The text of a value given as it is, as an object with a name, or as a list of either."""
    for item in as_list(value):
        name = item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and (text := " ".join(html.unescape(name).split())):
            return text
    return None


def as_list(value: object) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]
