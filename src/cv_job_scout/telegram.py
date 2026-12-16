"""Sends messages to the candidate's chat through the Telegram Bot API. Send-only: nothing reads updates."""

import html
import re
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from cv_job_scout.env import read_env

TOKEN_KEY = "TELEGRAM_BOT_TOKEN"  # noqa: S105 - the name of the key, not a token
CHAT_KEY = "TELEGRAM_CHAT_ID"
# In UTF-16 code units of the text that is left once the markup is parsed.
MESSAGE_LIMIT = 4096


class TelegramError(Exception):
    """The message did not reach the chat."""


class MissingSecretsError(Exception):
    """The `.env` file cannot be read or lacks a value. The message names the file and the keys."""


@dataclass(frozen=True)
class TelegramSecrets:
    token: str = field(repr=False)
    chat_id: str


def load_secrets(path: Path) -> TelegramSecrets:
    try:
        values = read_env(path)
    except (OSError, UnicodeDecodeError) as error:
        raise MissingSecretsError(f"{path}: {error}") from error
    if missing := [key for key in (TOKEN_KEY, CHAT_KEY) if not values.get(key)]:
        raise MissingSecretsError(f"{path}: missing {', '.join(missing)}")
    return TelegramSecrets(token=values[TOKEN_KEY], chat_id=values[CHAT_KEY])


def escape(text: str) -> str:
    """Plain text as it goes into an HTML message."""
    return html.escape(text, quote=False)


def link(text: str, url: str) -> str:
    return f'<a href="{html.escape(url)}">{escape(text)}</a>'


def fits(message: str) -> bool:
    """Whether Telegram takes the HTML as one message."""
    visible = html.unescape(re.sub(r"<[^>]*>", "", message))
    return len(visible.encode("utf-16-le")) // 2 <= MESSAGE_LIMIT


def join_blocks(blocks: list[str], separator: str = "\n\n") -> list[str]:
    """The blocks in as few messages as they fit in, in order. A block is never split."""
    messages: list[str] = []
    for block in blocks:
        if messages and fits(joined := f"{messages[-1]}{separator}{block}"):
            messages[-1] = joined
        else:
            messages.append(block)
    return messages


class TelegramBot:
    def __init__(self, http: httpx.Client, secrets: TelegramSecrets) -> None:
        self._http = http
        self._secrets = secrets

    def send(self, message: str) -> None:
        """Send one HTML message. Raises TelegramError, whatever went wrong, with the token cut out of it."""
        try:
            response = self._http.post(
                f"https://api.telegram.org/bot{self._secrets.token}/sendMessage",
                json={
                    "chat_id": self._secrets.chat_id,
                    "text": message,
                    "parse_mode": "HTML",
                    "link_preview_options": {"is_disabled": True},
                },
            )
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            # Not chained: the original error may show the request's URL, which has the token in it.
            raise self._error(f"{type(error).__name__}: {error}") from None
        try:
            body = response.json()
        except ValueError:
            body = None
        answer = body if isinstance(body, dict) else {}
        if response.is_error or not answer.get("ok"):
            reason = answer.get("description") or response.reason_phrase
            raise self._error(f"{response.status_code} {reason}")

    def _error(self, reason: str) -> TelegramError:
        return TelegramError(f"Telegram: {reason}".replace(self._secrets.token, "***"))
