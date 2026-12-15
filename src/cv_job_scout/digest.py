"""The digest: the best vacancies since the last one, as Markdown."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from cv_job_scout.models import ScoredVacancy
from cv_job_scout.settings import DigestSettings

# Score from which a vacancy gets the green mark rather than the yellow one.
GREEN_FROM = 80


@dataclass(frozen=True)
class Digest:
    text: str
    # Keys of the vacancies it lists.
    listed: list[str]


def build_digest(
    scored: Sequence[ScoredVacancy], reviewed: int, settings: DigestSettings
) -> Digest:
    """`reviewed` is how many vacancies the models looked at, dropped by triage or scored."""
    matches = sorted(
        (item for item in scored if item.result.score >= settings.threshold),
        key=lambda item: item.result.score,
        reverse=True,
    )
    if not matches:
        return Digest(f"No new matches ({reviewed} reviewed)\n", [])
    listed = matches[: settings.max_items]
    blocks = [item_text(item) for item in listed]
    counts = [
        (len(matches) - len(listed), "not shown"),
        (len(scored) - len(matches), "below threshold"),
    ]
    if rest := "\n".join(f"{count} more {what}" for count, what in counts if count):
        blocks.append(rest)
    return Digest("\n\n".join(blocks) + "\n", [item.vacancy.key for item in listed])


def item_text(item: ScoredVacancy) -> str:
    vacancy, result = item.vacancy, item.result
    mark = "🟢" if result.score >= GREEN_FROM else "🟡"
    lines = [
        f"**{mark} {result.score} · {link(vacancy.title, vacancy.url)} — {escape(vacancy.company)}**",
        f"📄 Resume: {escape(result.resume)}",
        f"🎯 Why: {escape(result.rationale)}",
    ]
    if result.flags:
        lines.append(f"🚩 Flags: {escape('; '.join(result.flags))}")
    return "\n".join(lines)


def escape(text: str) -> str:
    """The text on one line, with nothing in it that Markdown would read as markup."""
    return re.sub(r"([\\`*\[\]<])", r"\\\1", " ".join(text.split()))


def link(text: str, url: str) -> str:
    # Parentheses and spaces would end the link's target early.
    target = url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
    return f"[{escape(text)}]({target})"
