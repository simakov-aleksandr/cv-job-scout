"""What each run stores about itself, the alerts in the service block and `stats`."""

from datetime import timedelta
from typing import Any

import pytest

from cv_job_scout.cli import main
from cv_job_scout.evaluator import EvaluationError, ModelCall
from cv_job_scout.models import RunMetrics
from cv_job_scout.store import open_store
from cv_job_scout.workspace import load_workspace
from tests.conftest import (
    EU_FULLSTACK,
    EU_PRODUCT,
    LINEAR_BOARD,
    NA_FULLSTACK,
    Scout,
    model_usage,
)
from tests.test_resilience import (
    batch_keys,
    configure,
    key,
    list_vacancies,
    service_block,
)

HOUR = timedelta(hours=1)


@pytest.fixture
def ashby_job(ashby_linear: dict[str, Any]) -> dict[str, Any]:
    return ashby_linear["jobs"][0]


def metrics(scout: Scout) -> RunMetrics:
    """Of the latest run."""
    found = scout.runs()[-1].metrics
    assert found is not None
    return found


def test_a_run_stores_its_funnel_and_the_reasons_of_every_drop(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    with (scout.folder / "profile.toml").open("a", encoding="utf-8") as profile:
        profile.write('title_stop_words = ["nogo"]\n')
    ages = dict.fromkeys(
        ["nogo", "far", "away", "odd", "fine", "best", "first", "second"], HOUR
    )
    ages |= {"old": timedelta(days=8), "older": timedelta(days=9)}
    list_vacancies(scout, ashby_job, ages)
    jobs = {job["id"]: job for job in scout.boards.answers[LINEAR_BOARD]["jobs"]}
    jobs["second"]["title"] = jobs["first"]["title"]
    scout.evaluator.rejected = {
        key("far"): "requires_relocation",
        key("away"): "requires_relocation",
        key("odd"): "other",
    }
    scout.evaluator.decisions = {key("second"): "duplicate"}
    scout.evaluator.scores = {key("best"): 90}

    scout.run()

    assert metrics(scout) == RunMetrics(
        collected=10,
        filtered={"max_age_days": 2, "title_stop_words": 1},
        triaged=7,
        duplicates=1,
        rejected={"requires_relocation": 2, "other": 1},
        passed=3,
        scored=3,
        notified=1,
        usage=[model_usage("haiku", 0), model_usage("sonnet", 0)],
    )


def test_only_vacancies_that_join_the_queue_count_as_collected(
    scout: Scout, ashby_linear: dict[str, Any]
) -> None:
    # The source's first poll: without a date there is no telling how old it is.
    ashby_linear["jobs"][0]["publishedAt"] = None
    scout.evaluator.rejected = {NA_FULLSTACK: "other", EU_PRODUCT: "other"}
    scout.run()
    assert metrics(scout).collected == 2

    scout.run()
    assert metrics(scout) == RunMetrics()

    for job in ashby_linear["jobs"]:
        if job["id"] in NA_FULLSTACK:
            job["title"] = "Staff Engineer"
    scout.run()
    assert metrics(scout).collected == 1
    assert metrics(scout).triaged == 1


def test_a_run_sums_the_tokens_of_every_call_by_model(scout: Scout) -> None:
    configure(scout, "batch_size = 1", "concurrency = 2")
    scout.evaluator.tokens = 100
    scout.evaluator.scores = {EU_FULLSTACK: 90}

    def once_invalid_once_failed(call: ModelCall, answer: object) -> object:
        calls = [c for c in scout.evaluator.calls if c.batch == call.batch]
        is_first = len([c for c in calls if c.stage == call.stage]) == 1
        if call.stage == "triage" and is_first and batch_keys(call) == [EU_FULLSTACK]:
            return {"results": "none"}
        if call.stage == "score" and is_first and batch_keys(call) == [EU_PRODUCT]:
            raise EvaluationError("overloaded", (model_usage("sonnet", 7),))
        return answer

    scout.evaluator.distort = once_invalid_once_failed

    scout.run()

    # Three batches per stage. The invalid answer and the failed call were paid for too.
    assert metrics(scout).usage == [
        model_usage("haiku", 400),
        model_usage("sonnet", 307),
    ]


def test_a_run_that_fails_stores_what_it_got_to(scout: Scout) -> None:
    scout.evaluator.tokens = 100
    scout.evaluator.scores = {EU_FULLSTACK: 90}
    (scout.folder / "digests").write_text("not a folder", encoding="utf-8")

    with pytest.raises(FileExistsError):
        scout.run()

    assert scout.runs()[-1].status == "failed"
    stored = metrics(scout)
    assert (stored.collected, stored.passed, stored.scored) == (3, 3, 3)
    assert stored.notified == 0
    assert [usage.total for usage in stored.usage] == [1000, 1000]


def run_with(
    scout: Scout, ashby_job: dict[str, Any], passed: int, dropped: int
) -> None:
    """A run that triages this many new vacancies and has one of those that passed in its digest."""
    number = len(scout.runs())
    good = [f"good{number}n{n}" for n in range(passed)]
    bad = [f"bad{number}n{n}" for n in range(dropped)]
    list_vacancies(scout, ashby_job, dict.fromkeys(good + bad, HOUR))
    scout.evaluator.rejected = {key(name): "other" for name in bad}
    scout.evaluator.scores = {key(good[0]): 90} if good else {}
    scout.run()


@pytest.mark.parametrize(
    ("passed", "dropped", "alert"),
    [
        (
            3,
            17,
            "- Alert: 15% of vacancies passed triage, 40% on average in the last 2 runs that count",
        ),
        (
            13,
            7,
            "- Alert: 65% of vacancies passed triage, 40% on average in the last 2 runs that count",
        ),
        # 20% and 60%: just under the 25 points.
        (4, 16, None),
        (12, 8, None),
        # A change as sharp, in a run that triaged fewer than min_triaged.
        (0, 9, None),
    ],
)
def test_a_sharp_change_of_the_pass_rate_is_an_alert(
    scout: Scout,
    ashby_job: dict[str, Any],
    passed: int,
    dropped: int,
    alert: str | None,
) -> None:
    configure(
        scout, "[alerts]", "window = 2", "pass_rate_change = 0.25", "min_triaged = 10"
    )
    # Out of the window, then 30% and 50%. The run between them triaged too few to count.
    run_with(scout, ashby_job, 10, 0)
    run_with(scout, ashby_job, 3, 7)
    run_with(scout, ashby_job, 9, 0)
    run_with(scout, ashby_job, 5, 5)

    run_with(scout, ashby_job, passed, dropped)

    assert service_block(scout) == ([alert] if alert else [])


def test_a_pass_rate_change_of_exactly_the_threshold_is_an_alert(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    # 0.35 - 0.1 is a little less than 0.25 in floats.
    run_with(scout, ashby_job, 2, 18)
    run_with(scout, ashby_job, 7, 13)

    assert service_block(scout) == [
        "- Alert: 35% of vacancies passed triage, 10% on average in the last run that counts"
    ]


def test_the_first_run_that_counts_has_no_pass_rate_to_compare_with(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    run_with(scout, ashby_job, 1, 19)

    assert service_block(scout) == []


def test_empty_digests_in_a_row_are_an_alert(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    configure(scout, "[alerts]", "empty_digest_runs = 3")
    blocks = []
    for passed in (0, 0, 1, 0, 0, 0, 0):
        run_with(scout, ashby_job, passed, 1)
        blocks.append(service_block(scout))

    alert = "- Alert: nothing got into the digest {} runs in a row"
    assert blocks == [[], [], [], [], [], [alert.format(3)], [alert.format(4)]]


@pytest.mark.parametrize(
    ("tokens", "alert"),
    [
        (
            150,
            "- Alert: the run spent 3,000 tokens, 2.0 times the average of the last 2 runs that spent any",
        ),
        (149, None),
    ],
)
def test_a_token_jump_is_an_alert_in_the_digest_of_the_same_run(
    scout: Scout, ashby_job: dict[str, Any], tokens: int, alert: str | None
) -> None:
    configure(scout, "[alerts]", "window = 2", "token_jump = 2.0")
    # A call to triage and one to score in each run.
    for earlier in (900, 50, 100):
        scout.evaluator.tokens = earlier
        run_with(scout, ashby_job, 1, 0)
    # Nothing new, so no call: such a run says nothing about the usual spend.
    scout.run()

    scout.evaluator.tokens = tokens
    run_with(scout, ashby_job, 1, 0)

    assert service_block(scout) == ([alert] if alert else [])


def test_a_failed_run_is_not_compared_with(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    configure(scout, "[alerts]", "empty_digest_runs = 2")
    scout.evaluator.tokens = 10
    digests = scout.folder / "digests"
    digests.write_text("not a folder", encoding="utf-8")
    with pytest.raises(FileExistsError):
        run_with(scout, ashby_job, 0, 20)
    digests.unlink()

    scout.evaluator.tokens = 1000
    run_with(scout, ashby_job, 20, 0)

    assert service_block(scout) == []


def stats(scout: Scout, *options: str) -> int:
    return main(["stats", "--workspace", str(scout.folder), *options])


def test_stats_shows_each_run_s_funnel_reasons_and_tokens(
    scout: Scout, ashby_job: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    ages = dict.fromkeys(["far", "away", "odd", "best"], HOUR)
    list_vacancies(scout, ashby_job, ages | {"old": timedelta(days=8)})
    scout.evaluator.rejected = {
        key("odd"): "other",
        key("far"): "requires_relocation",
        key("away"): "requires_relocation",
    }
    scout.evaluator.scores = {key("best"): 90}
    scout.evaluator.tokens = 1234
    scout.run()
    first = scout.clock.current.astimezone()
    scout.clock.current += timedelta(hours=9)
    second = scout.clock.current.astimezone()
    scout.run()

    assert stats(scout) == 0

    assert capsys.readouterr().out == (
        f"Run 1, {first:%Y-%m-%d %H:%M}, done\n"
        "  Collected 5, dropped by hard conditions 1, triaged 4, duplicates 0, passed 1, scored 1, notified 1\n"
        "  Hard conditions: max_age_days 1\n"
        "  Rejection reasons: requires_relocation 2, other 1\n"
        "  Tokens: 24,680\n"
        "    haiku: 12,340 (input 1,234, output 2,468, cache read 3,702, cache write 4,936)\n"
        "    sonnet: 12,340 (input 1,234, output 2,468, cache read 3,702, cache write 4,936)\n"
        "\n"
        f"Run 2, {second:%Y-%m-%d %H:%M}, done\n"
        "  Collected 0, dropped by hard conditions 0, triaged 0, duplicates 0, passed 0, scored 0, notified 0\n"
        "  Tokens: 0\n"
    )


def test_stats_shows_only_the_last_runs_asked_for(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    for _ in range(3):
        scout.run()

    assert stats(scout, "--runs", "2") == 0

    output = capsys.readouterr().out
    assert [line for line in output.splitlines() if line.startswith("Run ")] == [
        f"Run {run.id}, {run.started_at.astimezone():%Y-%m-%d %H:%M}, done"
        for run in scout.runs()[1:]
    ]


def test_stats_says_that_a_killed_run_has_no_metrics(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    with open_store(load_workspace(scout.folder).db_path) as store:
        store.open_run(scout.clock())
    scout.run()

    stats(scout)

    started = f"{scout.clock.current.astimezone():%Y-%m-%d %H:%M}"
    assert capsys.readouterr().out.startswith(
        f"Run 1, {started}, abandoned\n  No metrics\n\nRun 2, "
    )


def test_stats_before_the_first_run_creates_nothing(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    # What is wrong with the candidate profile does not matter here.
    (scout.folder / "profile.toml").write_text("oops", encoding="utf-8")

    assert stats(scout) == 0

    assert capsys.readouterr().out == "No runs yet\n"
    assert not (scout.folder / "data").exists()


def test_stats_outside_a_workspace_says_so(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    (scout.folder / "cv-job-scout.toml").unlink()

    assert stats(scout) == 2

    assert "is not a workspace" in capsys.readouterr().err


@pytest.mark.parametrize("runs", ["0", "-1", "many"])
def test_stats_needs_a_positive_number_of_runs(
    scout: Scout, capsys: pytest.CaptureFixture[str], runs: str
) -> None:
    with pytest.raises(SystemExit):
        stats(scout, f"--runs={runs}")

    assert "must be a positive whole number" in capsys.readouterr().err
