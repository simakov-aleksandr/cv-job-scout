"""The digest: the best vacancies since the last one, as Markdown for the archive and HTML for Telegram."""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from cv_job_scout import telegram
from cv_job_scout.models import ScoredVacancy
from cv_job_scout.settings import DigestSettings

# Score from which a vacancy gets the green mark rather than the yellow one.
GREEN_FROM = 80
# Most characters of a service line in Telegram: the archive has it whole.
SERVICE_LINE_LENGTH = 500


@dataclass(frozen=True)
class Digest:
    # Markdown.
    text: str
    # The same as HTML, split to fit Telegram's message limit.
    messages: list[str]
    # Keys of the vacancies it lists.
    listed: list[str]


@dataclass(frozen=True)
class ServiceBlock:
    """What the candidate should know about how the run went. Failures are one line each, with the reason."""

    failed_sources: Sequence[str]
    # By name, how many runs in a row each has failed or listed nothing.
    broken_sources: Mapping[str, int]
    # By channel, how many of its links to vacancies could not be read.
    unread_links: Mapping[str, int]
    failed_batches: Sequence[str]
    # Why the subscription gave no more answers, if it did not.
    limit_reason: str | None
    # How many vacancies the run left in the queue: over the cap, of a failed batch or after the limit.
    waiting: int
    # How the run is unlike the ones before it.
    alerts: Sequence[str]

    def lines(self) -> list[str]:
        lines = [f"Source failed: {failure}" for failure in self.failed_sources]
        lines += [
            f"Source broken: {source}: failed or listed nothing {runs} runs in a row"
            for source, runs in self.broken_sources.items()
        ]
        lines += [
            f"{channel}: {count} link{'' if count == 1 else 's'} not read"
            for channel, count in self.unread_links.items()
        ]
        lines += [f"Model call failed: {failure}" for failure in self.failed_batches]
        if self.limit_reason:
            lines.append(f"Model calls stopped: {self.limit_reason}")
        if self.waiting:
            lines.append(f"Waiting for the next run: {self.waiting}")
        lines += [f"Alert: {alert}" for alert in self.alerts]
        return lines


@dataclass(frozen=True)
class Selection:
    """Which of the scored vacancies the digest lists, best first."""

    listed: Sequence[ScoredVacancy]
    # Reached the threshold, but did not fit in.
    not_shown: int
    below_threshold: int


def select(scored: Sequence[ScoredVacancy], settings: DigestSettings) -> Selection:
    matches = sorted(
        (item for item in scored if item.result.score >= settings.threshold),
        key=lambda item: item.result.score,
        reverse=True,
    )
    listed = matches[: settings.max_items]
    return Selection(
        listed, len(matches) - len(listed), below_threshold=len(scored) - len(matches)
    )


def build_digest(
    selection: Selection,
    reviewed: int,
    service: ServiceBlock,
) -> Digest:
    """`reviewed` is how many vacancies the models looked at, dropped by triage or scored."""
    listed = selection.listed
    counts = [
        (selection.not_shown, "not shown"),
        (selection.below_threshold, "below threshold"),
    ]
    rest = "\n".join(f"{count} more {what}" for count, what in counts if count)
    footer = [rest] if rest else []
    if not listed:
        footer = [f"No new matches ({reviewed} reviewed)"]
    lines = service.lines()
    text = [item_text(item, MARKDOWN) for item in listed] + footer
    if lines:
        text.append("\n".join(service_lines(lines, MARKDOWN)))
    messages = [item_message(item) for item in listed] + footer
    short_lines = [cut(one_line(line), SERVICE_LINE_LENGTH) for line in lines]
    # Many sources may fail at once: the block itself may not fit in a message.
    messages += telegram.join_blocks(service_lines(short_lines, HTML), separator="\n")
    return Digest(
        text="\n\n".join(text) + "\n",
        messages=telegram.join_blocks(messages),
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


def service_lines(lines: Sequence[str], markup: Markup) -> list[str]:
    """The service block, empty when there is nothing to say."""
    if not lines:
        return []
    return [
        markup.bold.format("⚙️ Service"),
        *(f"- {markup.escape(one_line(line))}" for line in lines),
    ]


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
