"""Teamtailor careers site RSS, undocumented: the whole board at https://<slug>/jobs.rss.

A company may run its careers site on its own domain, so the slug is the site's host.
"""

import re
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from xml.etree.ElementTree import Element

import httpx

from cv_job_scout.models import Vacancy, WorkplaceType
from cv_job_scout.sources.board_fields import place_name, place_names
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import html_to_text
from cv_job_scout.sources.xml_feed import child_text, parse_feed, required_text

BOARD_URL = "https://{slug}/jobs.rss"
# The path of a vacancy's page: /jobs/<id>-<title>
JOB_PATH = re.compile(r"/jobs/(\d+)(?:-[^/]*)?")
LOCATIONS = "{https://teamtailor.com/locations}"
# Other statuses do not tell hybrid from onsite.
REMOTE_STATUSES: dict[str, WorkplaceType] = {"fully": "remote", "hybrid": "hybrid"}


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    response = http.get(BOARD_URL.format(slug=board.slug))
    response.raise_for_status()
    return [
        normalize(board, item)
        for item in parse_feed(response.content, "rss").iter("item")
    ]


def fetch_company(http: httpx.Client, board: Board) -> str | None:
    response = http.get(BOARD_URL.format(slug=board.slug))
    response.raise_for_status()
    return parse_feed(response.content, "rss").findtext("channel/title")


def normalize(board: Board, item: Element) -> Vacancy:
    url = required_text(item, "link")
    job = JOB_PATH.fullmatch(urlsplit(url).path)
    if job is None:
        raise ValueError(f"no vacancy id in {url}")
    place = location(item)
    workplace_type = REMOTE_STATUSES.get(child_text(item, "remoteStatus"))
    if workplace_type is None and place and "remote" in place.lower():
        workplace_type = "remote"
    published_at = child_text(item, "pubDate")
    return Vacancy(
        key=f"{board.name}:{job[1]}",
        source=board.name,
        url=url,
        company=board.company,
        title=required_text(item, "title"),
        location=place,
        is_remote=workplace_type == "remote" if workplace_type else None,
        workplace_type=workplace_type,
        published_at=parsedate_to_datetime(published_at) if published_at else None,
        text=html_to_text(child_text(item, "description")),
    )


def location(item: Element) -> str | None:
    """The name of each location, with its city and country when the name does not say them."""
    places = []
    for element in item.iter(f"{LOCATIONS}location"):
        name = child_text(element, f"{LOCATIONS}name")
        address = place_name(
            child_text(element, f"{LOCATIONS}city"),
            child_text(element, f"{LOCATIONS}country"),
        )
        if name and address and name not in address:
            places.append(f"{name} ({address})")
        else:
            places.append(address or name)
    return place_names(places)
