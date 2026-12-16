"""Recruitee careers site API, undocumented: the whole board at <slug>.recruitee.com/api/offers/.

The key has the offer's slug, the last part of its page's address, not its numeric id.
"""

import re
from datetime import UTC, datetime
from typing import Any

import httpx

from cv_job_scout.models import SalaryPeriod, Vacancy, WorkplaceType
from cv_job_scout.sources.board_fields import place_name, stated_salary
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import html_to_text, join_sections

BOARD_URL = "https://{slug}.recruitee.com/api/offers/"
# The same API on the company's own domain.
SITE_URL = "https://{host}/api/offers/"
# An offer's `mailbox_email`.
MAILBOX = re.compile(r"[^@]+@([^@.]+)\.recruitee\.com")
# For example "2026-10-08 12:48:05 UTC".
PUBLISHED_AT = "%Y-%m-%d %H:%M:%S UTC"
# The offer's flags. An offer may set several: the candidate chooses.
WORKPLACE_TYPES: dict[str, WorkplaceType] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "on_site": "onsite",
}
SALARY_PERIODS: dict[str, SalaryPeriod] = {"month": "month", "year": "year"}


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    offers = fetch_offers(http, BOARD_URL.format(slug=board.slug))
    return [normalize(board, offer) for offer in offers]


def fetch_company(http: httpx.Client, board: Board) -> str | None:
    offers = fetch_offers(http, BOARD_URL.format(slug=board.slug))
    return offers[0].get("company_name") if offers else None


def fetch_slug(http: httpx.Client, host: str) -> str:
    """The slug of a careers site on the company's own domain, taken from the mailbox of one of its offers."""
    for offer in fetch_offers(http, SITE_URL.format(host=host)):
        if mailbox := MAILBOX.fullmatch(offer.get("mailbox_email") or ""):
            return mailbox[1]
    raise ValueError("no offer names the site's slug")


def fetch_offers(http: httpx.Client, url: str) -> list[dict[str, Any]]:
    response = http.get(url)
    response.raise_for_status()
    return response.json()["offers"]


def normalize(board: Board, offer: dict[str, Any]) -> Vacancy:
    published_at = offer.get("published_at")
    salary = offer.get("salary") or {}
    return Vacancy(
        key=f"{board.name}:{offer['slug']}",
        source=board.name,
        url=offer["careers_url"],
        company=board.company,
        title=offer["title"].strip(),
        location=(offer.get("location") or "").strip()
        or place_name(offer.get("city"), offer.get("country")),
        is_remote=offer.get("remote"),
        workplace_type=", ".join(
            name for flag, name in WORKPLACE_TYPES.items() if offer.get(flag)
        )
        or None,
        published_at=datetime.strptime(published_at, PUBLISHED_AT).replace(tzinfo=UTC)
        if published_at
        else None,
        text=join_sections(
            html_to_text(offer.get(field) or "")
            for field in ("description", "requirements")
        ),
        salary=stated_salary(
            salary.get("min"),
            salary.get("max"),
            salary.get("currency"),
            SALARY_PERIODS.get(salary.get("period") or ""),
        ),
    )
