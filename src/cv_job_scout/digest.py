"""The digest: the best vacancies since the last one, as Markdown for the archive and HTML for Telegram."""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from cv_job_scout import telegram
from cv_job_scout.models import ScoredVacancy
from cv_job_scout.settings import DigestSettings

# Score from which a vacancy gets the green mark rather than the yellow one.
GREEN_FROM = 80


@dataclass(frozen=True)
class Digest:
    # Markdown.
    text: str
    # The same as HTML, split to fit Telegram's message limit.
    messages: list[str]
    # Keys of the vacancies it lists.
    listed: list[str]


def build_digest(
    scored: Sequence[ScoredVacancy],
    reviewed: int,
    unread_links: Mapping[str, int],
    settings: DigestSettings,
) -> Digest:
    """`reviewed` is how many vacancies the models looked at, dropped by triage or scored.

    `unread_links` are how many links of each Telegram channel could not be read.
    """
    service = [
        f"⚠️ {channel}: {count} link{'' if count == 1 else 's'} not read"
        for channel, count in unread_links.items()
    ]
    service_block = ["\n".join(service)] if service else []
    matches = sorted(
        (item for item in scored if item.result.score >= settings.threshold),
        key=lambda item: item.result.score,
        reverse=True,
    )
    if not matches:
        text = f"No new matches ({reviewed} reviewed)"
        blocks = [text, *service_block]
        return Digest("\n\n".join(blocks) + "\n", telegram.join_blocks(blocks), [])
    listed = matches[: settings.max_items]
    counts = [
        (len(matches) - len(listed), "not shown"),
        (len(scored) - len(matches), "below threshold"),
    ]
    rest = "\n".join(f"{count} more {what}" for count, what in counts if count)
    footer = ([rest] if rest else []) + service_block
    return Digest(
        text="\n\n".join([item_text(item, MARKDOWN) for item in listed] + footer)
        + "\n",
        messages=telegram.join_blocks([item_message(item) for item in listed] + footer),
        listed=[item.vacancy.key for item in listed],
    )


def one_line(text: str) -> str:
    return " ".join(text.split())


def escape_markdown(text: str) -> str:
    """The text with nothing in it that Markdown would read as markup."""
    return re.sub(r"([\\`*\[\]<])", r"\\\1", text)


def markdown_link(text: str, url: str) -> str:
    # Parentheses and spaces would end the link's target early.
    target = url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
    return f"[{escape_markdown(text)}]({target})"


@dataclass(frozen=True)
class Markup:
    bold: str
    escape: Callable[[str], str]
    link: Callable[[str, str], str]


MARKDOWN = Markup("**{}**", escape_markdown, markdown_link)
HTML = Markup("<b>{}</b>", telegram.escape, telegram.link)


def item_text(item: ScoredVacancy, markup: Markup) -> str:
    vacancy, result = item.vacancy, item.result
    mark = "🟢" if result.score >= GREEN_FROM else "🟡"

    def plain(text: str) -> str:
        return markup.escape(one_line(text))

    title = markup.link(one_line(vacancy.title), vacancy.url)
    # An HN comment may not say whose vacancy it is.
    company = f" — {plain(vacancy.company)}" if vacancy.company else ""
    lines = [
        markup.bold.format(f"{mark} {result.score} · {title}{company}"),
        f"📄 Resume: {plain(result.resume)}",
        f"🎯 Why: {plain(result.rationale)}",
    ]
    if result.flags:
        lines.append(f"🚩 Flags: {plain('; '.join(result.flags))}")
    return "\n".join(lines)


def item_message(item: ScoredVacancy) -> str:
    """The item as HTML that fits in one message. One that is too long has its texts shortened."""
    message = item_text(item, HTML)
    return message if telegram.fits(message) else item_text(shortened(item), HTML)


def shortened(item: ScoredVacancy) -> ScoredVacancy:
    """The item with every text cut. The limits add up to less than a message even when each character counts as two."""
    vacancy, result = item.vacancy, item.result
    return ScoredVacancy(
        vacancy=vacancy.model_copy(
            update={
                "title": cut(vacancy.title, 200),
                "company": cut(vacancy.company, 100),
            }
        ),
        result=result.model_copy(
            update={
                "resume": cut(result.resume, 100),
                "rationale": cut(result.rationale, 1000),
                "flags": [cut("; ".join(result.flags), 500)] if result.flags else [],
            }
        ),
    )


def cut(text: str, length: int) -> str:
    return text if len(text) <= length else f"{text[: length - 1]}…"
