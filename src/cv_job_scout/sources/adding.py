"""`sources add`: from a URL to a checked `[[board]]` or `[[telegram]]` table in the workspace's `sources.toml`."""

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

import httpx
from pydantic import ValidationError

from cv_job_scout.sources import adapters
from cv_job_scout.sources.board_links import (
    BoardLink,
    RecruiteeSite,
    board_link,
    company_of_slug,
)
from cv_job_scout.sources.config import Board, Sources, TelegramChannel
from cv_job_scout.workspace import SOURCES_FILE, WorkspaceError, load_sources

PENDING_HINT = "If the company has no board on a supported ATS, add it to sources-pending.md with this link."
# One t.me link in its forms: the channel, its preview, or a post of either.
CHANNEL_URL = re.compile(
    r"(?:https?://)?(?:www\.)?(?:t|telegram)\.me/(?:s/)?([a-z][a-z0-9_]{3,31})(?:/\d+)?/?(?:[?#].*)?",
    re.IGNORECASE,
)
TELEGRAM_URL = re.compile(
    r"(?:https?://)?(?:www\.)?(?:t|telegram)\.me(?:/.*)?", re.IGNORECASE
)


class NotAddedError(Exception):
    """The source was not added. The message says why and what to do."""


def add_source(
    folder: Path, http: httpx.Client, url: str, company: str | None, *, force: bool
) -> str:
    """Add the board or the Telegram channel to the workspace, as `add_board` does."""
    url = url.strip()
    if not TELEGRAM_URL.fullmatch(url):
        return add_board(folder, http, url, company, force=force)
    match = CHANNEL_URL.fullmatch(url)
    if match is None:
        raise NotAddedError(
            f"{url}: not a link to a public channel, such as https://t.me/<channel>."
        )
    if company is not None:
        raise NotAddedError("--company is for boards: a channel has many employers.")
    return add_channel(folder, http, TelegramChannel(channel=match[1]), force=force)


def add_channel(
    folder: Path, http: httpx.Client, channel: TelegramChannel, *, force: bool
) -> str:
    settings, sources = load_sources(folder)
    path = folder / SOURCES_FILE
    for index, present in enumerate(sources.telegram):
        if present.name == channel.name:
            where = table_location(path, "telegram", index, len(sources.telegram))
            return already_there(present, where)
    try:
        count = len(adapters.fetch_posts(http, channel, settings.source_timeout))
    except adapters.SourceError as error:
        outcome, answered = str(error), False
    else:
        outcome = "1 post" if count == 1 else f"{count or 'no'} posts"
        answered = count > 0
    if not answered and not force:
        raise NotAddedError(
            f"{channel.name}: {outcome}. Nothing is written, --force adds the channel anyway."
        )
    append_table(
        path,
        "telegram",
        f"[[telegram]]\nchannel = {toml_string(channel.channel)}\n",
    )
    return f"Added {channel.name}, {outcome}: {path}"


def already_there(present: Board | TelegramChannel, where: str) -> str:
    state = "" if present.enabled else ", disabled"
    return f"{present.name} is already there{state}: {where}"


def add_board(
    folder: Path, http: httpx.Client, url: str, company: str | None, *, force: bool
) -> str:
    """Add the board to the workspace and return what was done. A board that is already there is left as it is.

    With `force` a board that does not answer or has no vacancies is added too, unless it is only guessed to be one.
    Raises NotAddedError, or WorkspaceError when the workspace's files do not let it be added.
    """
    settings, sources = load_sources(folder)
    path = folder / SOURCES_FILE
    timeout = settings.source_timeout
    link = board_link(url)
    if link is None:
        raise NotAddedError(
            f"{url}: not a board of a supported ATS. "
            "If the careers site is on the company's own domain, try a link to one of its vacancies. "
            + PENDING_HINT
        )
    if isinstance(link, RecruiteeSite):
        link = find_recruitee_board(http, link, timeout)
    board = Board(
        adapter=link.adapter,
        slug=link.slug,
        eu=link.eu,
        company=company or company_of_slug(link),
    )
    for index, present in enumerate(sources.board):
        if present.name.lower() == board.name.lower():
            where = table_location(path, "board", index, len(sources.board))
            if present.eu != board.eu:
                raise NotAddedError(
                    f"{board.name}: {where} has a board of this name on the other Lever instance, "
                    "and only one of them can be listed."
                )
            return already_there(present, where)
    probe = probe_board(http, board, timeout)
    if link.is_guess and not probe.answered:
        raise NotAddedError(
            f"{link.slug}: {probe.outcome}. It could not be read as a Teamtailor careers site. {PENDING_HINT}"
        )
    if not probe.has_vacancies and not force:
        raise NotAddedError(
            f"{board.name}: {probe.outcome}. Nothing is written, --force adds the board anyway."
        )
    if probe.answered and company is None:
        board = named_by_its_api(http, board, timeout)
    append_table(path, "board", board_table(board))
    return f"Added {board.name} ({board.company}), {probe.outcome}: {path}"


@dataclass(frozen=True)
class Probe:
    answered: bool
    has_vacancies: bool
    # For the candidate: how many vacancies there are, or why the board could not be read.
    outcome: str


def probe_board(http: httpx.Client, board: Board, timeout: float) -> Probe:
    try:
        count = len(adapters.fetch(http, board, timeout))
    except adapters.SourceError as error:
        return Probe(answered=False, has_vacancies=False, outcome=str(error))
    outcome = "1 vacancy" if count == 1 else f"{count or 'no'} vacancies"
    return Probe(answered=True, has_vacancies=count > 0, outcome=outcome)


def find_recruitee_board(
    http: httpx.Client, site: RecruiteeSite, timeout: float
) -> BoardLink:
    try:
        return BoardLink(
            "recruitee", adapters.fetch_recruitee_slug(http, site.host, timeout)
        )
    except adapters.SourceError as error:
        raise NotAddedError(
            f"{site.host}: {error}. It looks like a Recruitee careers site, but its slug was not found: "
            f"try https://<slug>.recruitee.com. {PENDING_HINT}"
        ) from error


def named_by_its_api(http: httpx.Client, board: Board, timeout: float) -> Board:
    """The board with the company's name its API gives, if it does."""
    try:
        company = adapters.fetch_company(http, board, timeout)
    except adapters.SourceError:
        return board
    return board.model_copy(update={"company": company}) if company else board


def table_location(path: Path, kind: str, index: int, count: int) -> str:
    """The file and, unless the tables are written in some unusual way, the line of the table number `index` of its kind."""
    header = re.compile(rf"[ \t]*\[\[[ \t]*{kind}[ \t]*\]\]")
    lines = [
        number
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if header.match(line)
    ]
    return f"{path}:{lines[index]}" if len(lines) == count else str(path)


def append_table(path: Path, kind: str, table: str) -> None:
    """Write the table after everything the file has, which stays as it is, byte for byte."""
    text = path.read_text(encoding="utf-8")
    addition = f"{'' if not text or text.endswith('\n') else '\n'}\n{table}"
    try:
        Sources.model_validate(tomllib.loads(text + addition))
    except (tomllib.TOMLDecodeError, ValidationError) as error:
        raise WorkspaceError(
            [
                f"{SOURCES_FILE}: a [[{kind}]] table cannot be added at its end ({error}). Add it by hand:\n{table}"
            ]
        ) from error
    with path.open("a", encoding="utf-8") as file:
        file.write(addition)


def board_table(board: Board) -> str:
    lines = [
        "[[board]]",
        f"adapter = {toml_string(board.adapter)}",
        f"slug = {toml_string(board.slug)}",
        f"company = {toml_string(board.company)}",
    ]
    if board.eu:
        lines.append("eu = true")
    return "\n".join(lines) + "\n"


def toml_string(value: str) -> str:
    # JSON's escapes are all valid in a TOML basic string.
    return json.dumps(value, ensure_ascii=False)
