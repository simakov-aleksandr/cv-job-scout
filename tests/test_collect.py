import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from cv_job_scout.models import Salary
from tests.conftest import (
    EU_FULLSTACK,
    EU_PRODUCT,
    LINEAR_BOARD,
    NA_FULLSTACK,
    Scout,
    Slow,
)


def test_listed_ashby_jobs_become_new_vacancies(scout: Scout) -> None:
    scout.evaluator.failing = {"triage"}

    scout.run()

    assert scout.statuses() == {
        EU_FULLSTACK: "new",
        NA_FULLSTACK: "new",
        EU_PRODUCT: "new",
    }
    vacancy = scout.vacancies()[EU_FULLSTACK]
    assert vacancy.source == "ashby:linear"
    assert vacancy.company == "Linear"
    assert vacancy.title == "Senior Fullstack Engineer"
    assert (
        vacancy.url
        == "https://jobs.ashbyhq.com/linear/d3bc1ced-3ce4-4086-a050-555055dbb1ff"
    )
    assert vacancy.location == "Europe"
    assert vacancy.is_remote is True
    assert vacancy.workplace_type == "Remote"
    assert vacancy.published_at == datetime(2026, 10, 5, 20, 13, 45, 158000, tzinfo=UTC)
    assert vacancy.text.startswith("At Linear, we're building")


def test_a_vacancy_older_than_max_age_days_is_filtered(scout: Scout) -> None:
    scout.evaluator.failing = {"triage"}
    # Seven days after the first vacancy was published and a minute more.
    scout.clock.current = datetime(2026, 10, 12, 20, 15, tzinfo=UTC)

    scout.run()

    assert scout.statuses() == {
        EU_FULLSTACK: "filtered",
        NA_FULLSTACK: "new",
        EU_PRODUCT: "new",
    }
    assert scout.vacancies()[EU_FULLSTACK].hard_condition == "max_age_days"


def test_a_vacancy_left_in_the_queue_is_checked_again_in_the_next_run(
    scout: Scout,
) -> None:
    scout.evaluator.failing = {"triage"}
    scout.run()

    scout.clock.current = datetime(2026, 10, 12, 20, 15, tzinfo=UTC)
    scout.boards.answers[LINEAR_BOARD] = {"jobs": []}
    scout.run()

    assert scout.statuses()[EU_FULLSTACK] == "filtered"


def test_a_vacancy_that_waited_for_scoring_too_long_is_filtered(scout: Scout) -> None:
    scout.evaluator.failing = {"score"}
    scout.run()

    scout.evaluator.failing = set()
    scout.clock.current = datetime(2026, 10, 12, 20, 15, tzinfo=UTC)
    scout.run()

    assert scout.statuses() == {
        EU_FULLSTACK: "filtered",
        NA_FULLSTACK: "scored",
        EU_PRODUCT: "scored",
    }


def test_max_age_days_may_be_longer_than_history(scout: Scout) -> None:
    candidate_profile = scout.folder / "profile.toml"
    text = candidate_profile.read_text(encoding="utf-8")
    text = text.replace("max_age_days = 7", "max_age_days = 999999")
    candidate_profile.write_text(text, encoding="utf-8")

    scout.run()

    assert "filtered" not in scout.statuses().values()


def test_undated_vacancies_of_a_first_poll_are_the_baseline(
    scout: Scout, ashby_linear: dict[str, Any]
) -> None:
    dated, undated, late = ashby_linear["jobs"][:3]
    undated["publishedAt"] = late["publishedAt"] = None
    ashby_linear["jobs"] = [dated, undated]
    scout.run()

    ashby_linear["jobs"] = [dated, undated, late]
    scout.clock.current += timedelta(hours=9)
    scout.run()

    # Only the vacancy that appeared after the first poll is known to be new.
    assert scout.evaluator.keys("triage") == [[EU_FULLSTACK], [EU_PRODUCT]]
    assert scout.statuses()[NA_FULLSTACK] == "baseline"


def test_a_failed_poll_is_not_a_first_poll(
    scout: Scout, ashby_linear: dict[str, Any]
) -> None:
    ashby_linear["jobs"][0]["publishedAt"] = None
    scout.boards.answers[LINEAR_BOARD] = 503
    assert scout.run().failures == ["ashby:linear: HTTP 503"]

    scout.boards.answers[LINEAR_BOARD] = ashby_linear
    scout.run()

    assert scout.statuses()[EU_FULLSTACK] == "baseline"


def test_a_failed_board_does_not_stop_the_others(scout: Scout) -> None:
    sources = scout.folder / "sources.toml"
    broken = '[[board]]\nadapter = "ashby"\nslug = "acme"\ncompany = "Acme"\n'
    sources.write_text(broken + sources.read_text(encoding="utf-8"), encoding="utf-8")
    scout.boards.answers[LINEAR_BOARD.replace("linear", "acme")] = {"unexpected": True}

    result = scout.run()

    assert len(scout.vacancies()) == 3
    assert result.failures == ["ashby:acme: unexpected answer: KeyError: 'jobs'"]


@pytest.mark.parametrize(
    "answer",
    [
        # Sends nothing for longer than the board has.
        Slow([b'{"jobs": []}'], pause=60),
        # Never silent for long, but takes three seconds to send it all.
        Slow([b'{"jobs": ', *[b" "] * 60, b"[]}"], pause=0.05),
    ],
    ids=["hanging", "trickling"],
)
def test_a_board_that_takes_too_long_fails_without_holding_up_the_run(
    scout: Scout, answer: Slow
) -> None:
    (scout.folder / "cv-job-scout.toml").write_text(
        "source_timeout = 0.3\n", encoding="utf-8"
    )
    add_to_board(scout, '[[board]]\nadapter = "ashby"\nslug = "acme"\ncompany = "A"\n')
    scout.boards.answers[LINEAR_BOARD.replace("linear", "acme")] = answer
    started = time.monotonic()

    result = scout.run()

    assert result.failures == ["ashby:acme: timed out"]
    assert len(scout.vacancies()) == 3
    assert time.monotonic() - started < 2


def test_a_monthly_or_yearly_salary_and_an_html_description_are_read(
    scout: Scout, ashby_linear: dict[str, Any]
) -> None:
    yearly, hourly = ashby_linear["jobs"][:2]
    amount = {
        "compensationType": "Salary",
        "currencyCode": "EUR",
        "minValue": 90000,
        "maxValue": 120000,
    }
    yearly["compensation"]["summaryComponents"] = [
        {"compensationType": "EquityPercentage", "interval": "NONE"},
        amount | {"interval": "1 YEAR"},
    ]
    hourly["compensation"]["summaryComponents"] = [amount | {"interval": "1 HOUR"}]
    del yearly["descriptionPlain"]
    yearly["descriptionHtml"] = (
        "<p>Build&nbsp;things</p><ul><li>React</li></ul><style>p {}</style>"
    )

    scout.run()

    vacancies = scout.vacancies()
    stated = vacancies[EU_FULLSTACK]
    assert stated.salary == Salary(min=90000, max=120000, currency="EUR", period="year")
    assert stated.text == "Build things\n- React"
    assert vacancies[NA_FULLSTACK].salary is None


@pytest.fixture
def new_york(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The candidate's clock is UTC-4."""
    if not hasattr(time, "tzset"):
        pytest.skip("the time zone of a process cannot be changed on Windows")
    with monkeypatch.context() as patch:
        patch.setenv("TZ", "America/New_York")
        time.tzset()
        yield
    time.tzset()


def add_to_board(scout: Scout, line: str) -> None:
    with (scout.folder / "sources.toml").open("a", encoding="utf-8") as file:
        file.write(line)


@pytest.mark.usefixtures("new_york")
@pytest.mark.parametrize("first_answer", ["read", "failed"])
def test_a_daily_board_is_polled_only_by_the_first_run_of_the_local_day(
    scout: Scout, first_answer: str
) -> None:
    add_to_board(scout, 'frequency = "daily"\n')
    if first_answer == "failed":
        scout.boards.answers[LINEAR_BOARD] = 503
    polls = []
    for now in (
        datetime(2026, 10, 9, 13, 0, tzinfo=UTC),  # 09:00 in New York
        datetime(2026, 10, 10, 2, 0, tzinfo=UTC),  # 22:00, the next day in UTC
        datetime(2026, 10, 10, 4, 30, tzinfo=UTC),  # 00:30 of the next day
        datetime(2026, 10, 10, 13, 0, tzinfo=UTC),  # 09:00
    ):
        scout.clock.current = now
        scout.run()
        polls.append(len(scout.boards.requested))

    assert polls == [1, 1, 2, 2]


def test_a_board_is_polled_by_every_run_by_default(scout: Scout) -> None:
    scout.run()
    scout.run()

    assert len(scout.boards.requested) == 2


def test_a_disabled_board_is_not_polled(scout: Scout) -> None:
    add_to_board(scout, "enabled = false\n")

    assert scout.run().failures == []

    assert scout.boards.requested == []
    assert scout.vacancies() == {}
