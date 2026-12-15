"""Gem job board API, undocumented: the whole board at api.gem.com/job_board/v0/<slug>/job_posts/. It gives no salary."""

from typing import Any

import httpx

from cv_job_scout.models import Vacancy, WorkplaceType
from cv_job_scout.sources.board_fields import place_names
from cv_job_scout.sources.config import Board
from cv_job_scout.sources.html_text import html_to_text

BOARD_URL = "https://api.gem.com/job_board/v0/{slug}/job_posts/"
WORKPLACE_TYPES: dict[str, WorkplaceType] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "in_office": "onsite",
}


def fetch(http: httpx.Client, board: Board) -> list[Vacancy]:
    response = http.get(BOARD_URL.format(slug=board.slug))
    response.raise_for_status()
    return [normalize(board, post) for post in response.json()]


def normalize(board: Board, post: dict[str, Any]) -> Vacancy:
    text = html_to_text(post.get("content") or "")
    if not text:
        raise ValueError(f"post {post['id']} without a description")
    workplace_type = WORKPLACE_TYPES.get(post.get("location_type") or "")
    return Vacancy(
        key=f"{board.name}:{post['id']}",
        source=board.name,
        url=post["absolute_url"],
        company=board.company,
        title=post["title"].strip(),
        # The vacancy's own location and its offices'.
        location=place_names(
            ((place.get("location") or {}).get("name") or "").strip()
            for place in (post, *(post.get("offices") or []))
        ),
        is_remote=workplace_type == "remote" if workplace_type else None,
        workplace_type=workplace_type,
        published_at=post.get("first_published_at"),
        text=text,
    )
