import pytest

from cv_job_scout.cli import main
from tests.conftest import BOT_TOKEN, Scout


def telegram_test(scout: Scout) -> int:
    return main(
        ["telegram", "test", "--workspace", str(scout.folder)],
        http=scout.boards.client(),
    )


def test_telegram_test_sends_one_message_to_the_chat(scout: Scout) -> None:
    assert telegram_test(scout) == 0

    assert scout.telegram.payloads == [
        {
            "chat_id": "42",
            "text": "cv-job-scout can send messages to this chat.",
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
    ]


def test_telegram_test_reports_the_api_error(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    scout.telegram.error = "Bad Request: chat not found"

    assert telegram_test(scout) == 1

    assert "400 Bad Request: chat not found" in capsys.readouterr().err


def test_a_network_error_is_reported_without_the_token(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    scout.telegram.unreachable = True

    assert telegram_test(scout) == 1

    error = capsys.readouterr().err
    assert "no route" in error
    assert BOT_TOKEN not in error


def test_env_values_may_be_quoted_and_exported(scout: Scout) -> None:
    (scout.folder / ".env").write_text(
        f"# Telegram\nexport TELEGRAM_BOT_TOKEN=\"{BOT_TOKEN}\"\n\nTELEGRAM_CHAT_ID = '42'\n",
        encoding="utf-8",
    )

    assert telegram_test(scout) == 0

    assert scout.telegram.payloads[0]["chat_id"] == "42"


def test_env_may_start_with_the_mark_windows_editors_add(scout: Scout) -> None:
    path = scout.folder / ".env"
    path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8-sig")

    assert telegram_test(scout) == 0


@pytest.mark.parametrize(
    ("env", "missing"),
    [
        (None, "TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID"),
        (f"TELEGRAM_BOT_TOKEN={BOT_TOKEN}\nTELEGRAM_CHAT_ID=\n", "TELEGRAM_CHAT_ID"),
    ],
)
def test_a_missing_env_value_is_named(
    scout: Scout, capsys: pytest.CaptureFixture[str], env: str | None, missing: str
) -> None:
    path = scout.folder / ".env"
    path.unlink()
    if env:
        path.write_text(env, encoding="utf-8")

    assert telegram_test(scout) == 2

    assert capsys.readouterr().err == f"{path}: missing {missing}\n"
    assert scout.telegram.payloads == []
