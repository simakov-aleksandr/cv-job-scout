"""What `run` sends to Telegram."""

import html
import re
from typing import Any

import pytest

from tests.conftest import EU_FULLSTACK, EU_PRODUCT, NA_FULLSTACK, Scout
from tests.test_cli import run_command
from tests.test_digest import digest_text


def visible_length(message: str) -> int:
    """As Telegram counts it: without the markup, in UTF-16 code units."""
    return len(html.unescape(re.sub(r"<[^>]*>", "", message)).encode("utf-16-le")) // 2


def rationale_of(scout: Scout, text: str) -> None:
    """Make the scorer give every vacancy this rationale."""

    def distort(_call: object, answer: dict[str, Any]) -> object:
        for result in answer["results"]:
            if "rationale" in result:
                result["rationale"] = text
        return answer

    scout.evaluator.distort = distort


def test_run_sends_the_digest_it_archives(scout: Scout) -> None:
    scout.evaluator.scores = {EU_FULLSTACK: 70, NA_FULLSTACK: 69, EU_PRODUCT: 88}
    rationale_of(scout, "R&D,\n<5 people")

    assert run_command(scout) == 0

    [message] = scout.telegram.texts
    assert message == (
        '<b>🟢 88 · <a href="https://jobs.ashbyhq.com/linear/069c4628-88d7-4e4d-b393-c996fc7f3076">'
        "Senior Product Engineer</a> — Linear</b>\n"
        "📄 Resume: fullstack-en\n"
        "🎯 Why: R&amp;D, &lt;5 people\n"
        "\n"
        '<b>🟡 70 · <a href="https://jobs.ashbyhq.com/linear/d3bc1ced-3ce4-4086-a050-555055dbb1ff">'
        "Senior Fullstack Engineer</a> — Linear</b>\n"
        "📄 Resume: fullstack-en\n"
        "🎯 Why: R&amp;D, &lt;5 people\n"
        "\n"
        "1 more below threshold"
    )
    assert "🟢 88" in digest_text(scout)
    assert "🟡 70" in digest_text(scout)


def test_run_says_when_there_is_nothing_new(scout: Scout) -> None:
    run_command(scout)

    assert scout.telegram.texts == ["No new matches (3 reviewed)"]


def test_a_long_digest_is_split_between_items(scout: Scout) -> None:
    scout.evaluator.scores = {EU_FULLSTACK: 90, NA_FULLSTACK: 85, EU_PRODUCT: 80}
    # Two code units each, so the third item does not fit next to the first two.
    rationale_of(scout, "🦀" * 900)

    assert run_command(scout) == 0

    first, second = scout.telegram.texts
    assert [first.count("🎯"), second.count("🎯")] == [2, 1]
    for message in (first, second):
        assert message.startswith("<b>🟢")
        assert message.endswith("🦀")
        assert visible_length(message) <= 4096


def test_an_item_longer_than_a_message_is_shortened_only_in_telegram(
    scout: Scout,
) -> None:
    scout.evaluator.scores = {EU_FULLSTACK: 90}
    rationale_of(scout, "🦀" * 5000)

    assert run_command(scout) == 0

    [message] = scout.telegram.texts
    assert visible_length(message) <= 4096
    assert "🦀…" in message
    assert "🦀" * 5000 in digest_text(scout)


def test_a_digest_that_was_not_sent_stays_archived(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    scout.evaluator.scores = {EU_FULLSTACK: 90}
    scout.telegram.error = "Forbidden: bot was blocked by the user"

    assert run_command(scout) == 1

    assert "🟢 90" in digest_text(scout)
    assert scout.statuses()[EU_FULLSTACK] == "notified"
    assert scout.runs()[0].status == "done"
    # The digest itself, with no failure message after it.
    assert len(scout.telegram.payloads) == 1
    assert "bot was blocked by the user" in capsys.readouterr().err
    assert "bot was blocked by the user" in log_text(scout)


def test_a_digest_sent_in_part_is_reported_as_such(scout: Scout) -> None:
    scout.evaluator.scores = {EU_FULLSTACK: 90, NA_FULLSTACK: 85, EU_PRODUCT: 80}
    rationale_of(scout, "🦀" * 900)
    scout.telegram.error = "Too Many Requests"
    scout.telegram.accepted = 1

    assert run_command(scout) == 1

    assert "digest not sent in full, 1 of 2 messages arrived: " in log_text(scout)


def log_text(scout: Scout) -> str:
    return (scout.folder / "logs" / "cv-job-scout.log").read_text(encoding="utf-8")


def test_a_run_that_raises_sends_one_failure_message(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    def breaks(_call: object, _answer: object) -> object:
        raise RuntimeError("disk <full>\nsecond line")

    scout.evaluator.distort = breaks

    assert run_command(scout) == 1

    log_file = scout.folder / "logs" / "cv-job-scout.log"
    assert scout.telegram.texts == [
        f"❌ Run failed: RuntimeError: disk &lt;full&gt;\nLog: {log_file}"
    ]
    assert scout.runs()[0].status == "failed"
    assert "RuntimeError: disk <full>" in capsys.readouterr().err
    assert "Run failed: RuntimeError: disk <full>" in log_text(scout)
    assert "Traceback" in log_text(scout)


def test_a_failure_message_that_cannot_be_sent_is_logged(scout: Scout) -> None:
    (scout.folder / "data").write_text("not a folder", encoding="utf-8")
    scout.telegram.error = "Unauthorized"

    assert run_command(scout) == 1

    assert "Run failed: " in log_text(scout)
    assert "failure message not sent: Telegram: 400 Unauthorized" in log_text(scout)


def test_a_failed_run_with_no_send_is_only_logged(scout: Scout) -> None:
    (scout.folder / "data").write_text("not a folder", encoding="utf-8")

    assert run_command(scout, "--no-send") == 1

    assert scout.telegram.payloads == []
    assert "Run failed: " in log_text(scout)


def test_a_failure_that_cannot_be_logged_is_still_sent(scout: Scout) -> None:
    for name in ("data", "logs"):
        (scout.folder / name).write_text("not a folder", encoding="utf-8")

    assert run_command(scout) == 1

    assert len(scout.telegram.texts) == 1


def test_a_run_stopped_by_a_mistake_in_the_workspace_sends_a_failure_message(
    scout: Scout,
) -> None:
    (scout.folder / "cv-job-scout.toml").write_text("batchsize = 5\n", encoding="utf-8")

    assert run_command(scout) == 2

    [message] = scout.telegram.texts
    assert "cv-job-scout.toml: batchsize: " in message
    assert "cv-job-scout.toml: batchsize: " in log_text(scout)
