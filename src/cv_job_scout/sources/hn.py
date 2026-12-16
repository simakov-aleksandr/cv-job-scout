"""HN "Ask HN: Who is hiring?": each top-level comment of the newest monthly thread is one vacancy.

A comment that offers several roles stays one vacancy: they share its text and its page. Its `roles` list them.

The thread is found through Algolia (https://hn.algolia.com/api), which also serves it whole in one request.
"""

import re
import textwrap
from typing import Any

import httpx

from cv_job_scout.models import Vacancy
from cv_job_scout.sources.config import Aggregator
from cv_job_scout.sources.html_text import html_to_text

SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"
THREAD_URL = "https://hn.algolia.com/api/v1/items/{id}"
COMMENT_URL = "https://news.ycombinator.com/item?id={id}"
THREAD_TITLE = "Ask HN: Who is hiring?"
TITLE_LIMIT = 150
# A header names the company first: "Acme | Senior Engineer | Remote", "Acme (YC W24) — Engineer".
HEADER_SEPARATOR = re.compile(r"\s+[—–-]\s+|\s*\|\s*")  # noqa: RUF001 - dashes people use
PARENTHESES = re.compile(r"\s*\(.*?\)\s*")
LINK = re.compile(r"(https?://|\bwww\.)[^\s)]+")
EMPTY_PARENTHESES = re.compile(r"\(\s*\)")
# "Remote Senior Engineer", "Role: Head of Robotics": what leads a part is not the role itself.
# "Remote-first" is left whole.
ROLE_PREFIX = re.compile(
    r"^((remote|onsite|on-site|hybrid|in-person|in office)(?![\w-])|roles?:)[\s,:/]*",
    re.IGNORECASE,
)
# The rest of the header is locations, terms, pay and stack. A role is told from them by a word like these.
ROLE = re.compile(
    r"\b(engineer|engineering|eng|developer|programmer|architect|scientist|researcher|designer|manager|lead"
    r"|director|consultant|analyst|specialist|advocate|coordinator|executive|intern|internship)s?\b"
    r"|\b(head of|vp|cto|ceo|coo|cfo|swe|sde|sre|mts|member of technical staff|(multiple|open) (\w+ )?roles)\b",
    re.IGNORECASE,
)


def fetch(http: httpx.Client, aggregator: Aggregator) -> list[Vacancy]:
    response = http.get(THREAD_URL.format(id=newest_thread(http)))
    response.raise_for_status()
    # A deleted comment has no text. Comments that are no vacancy are left to triage.
    return [
        normalize(aggregator, comment, text)
        for comment in response.json()["children"]
        if (text := html_to_text(comment.get("text") or ""))
    ]


def newest_thread(http: httpx.Client) -> str:
    """The id of the current month's thread, or of the last month's until the new one is posted."""
    # The same account posts "Who wants to be hired?" and "Freelancer?" threads.
    response = http.get(
        SEARCH_URL, params={"tags": "story,author_whoishiring", "hitsPerPage": 10}
    )
    response.raise_for_status()
    threads = [
        hit for hit in response.json()["hits"] if hit["title"].startswith(THREAD_TITLE)
    ]
    if not threads:
        raise ValueError(f'no "{THREAD_TITLE}" thread among the latest ones')
    return max(threads, key=lambda hit: hit["created_at_i"])["objectID"]


def normalize(aggregator: Aggregator, comment: dict[str, Any], text: str) -> Vacancy:
    header = text.splitlines()[0]
    named = roles(header)
    return Vacancy(
        key=f"{aggregator.name}:{comment['id']}",
        source=aggregator.name,
        url=COMMENT_URL.format(id=comment["id"]),
        company=company(header),
        # A header may be a whole paragraph. The text has it in full.
        title=textwrap.shorten(
            " | ".join(named) or header, TITLE_LIMIT, placeholder="…"
        ),
        roles=named if len(named) > 1 else (),
        published_at=comment["created_at"],
        text=text,
    )


def company(header: str) -> str:
    """The header's first part. Empty when the header has no parts: there is no telling then."""
    first, *rest = HEADER_SEPARATOR.split(header, maxsplit=1)
    return PARENTHESES.sub(" ", without_links(first)).strip() if rest else ""


def roles(header: str) -> tuple[str, ...]:
    """The header's parts that name a role, past the company."""
    parts = (
        ROLE_PREFIX.sub("", without_links(part))
        for part in HEADER_SEPARATOR.split(header)[1:]
    )
    return tuple(part for part in parts if ROLE.search(part))


def without_links(part: str) -> str:
    return EMPTY_PARENTHESES.sub("", LINK.sub("", part)).strip()
