"""What keeps a run honest when there is too much to evaluate or something goes wrong."""

import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Mapping
from datetime import timedelta
from typing import Any

import pytest

from cv_job_scout.evaluator import (
    ClaudeEvaluator,
    EvaluationError,
    ModelCall,
    SubscriptionLimitError,
)
from cv_job_scout.pipeline import run
from cv_job_scout.workspace import load_workspace
from tests.conftest import (
    EU_FULLSTACK,
    EU_PRODUCT,
    LINEAR_BOARD,
    NA_FULLSTACK,
    Scout,
    batch_items,
)
from tests.test_cli import run_command
from tests.test_delivery import visible_length
from tests.test_digest import digest_text


def configure(scout: Scout, *lines: str) -> None:
    (scout.folder / "cv-job-scout.toml").write_text(
        "".join(f"{line}\n" for line in lines), encoding="utf-8"
    )


def key(name: str) -> str:
    return f"ashby:linear:{name}"


@pytest.fixture
def ashby_job(ashby_linear: dict[str, Any]) -> dict[str, Any]:
    return ashby_linear["jobs"][0]


def list_vacancies(
    scout: Scout, ashby_job: dict[str, Any], ages: Mapping[str, timedelta | None]
) -> None:
    """Linear's board lists these vacancies, by id, published this long ago. One without an age has no date."""
    scout.boards.answers[LINEAR_BOARD] = {
        "jobs": [
            ashby_job
            | {
                "id": name,
                # Not similar to each other, so none is a possible duplicate of another.
                "title": f"{name} {name[::-1]}",
                "publishedAt": (scout.clock.current - age).isoformat()
                if age is not None
                else None,
            }
            for name, age in ages.items()
        ]
    }


def evaluated(scout: Scout) -> list[str]:
    """The vacancies triage got so far, in its order."""
    return [key for batch in scout.evaluator.keys("triage") for key in batch]


def test_vacancies_over_the_cap_go_first_in_the_next_run(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    configure(scout, "max_candidates = 20", "concurrency = 1")
    # Oldest first on the board, and triaged in that order.
    ages = {f"old{n:02}": timedelta(hours=n) for n in range(30, 0, -1)}
    list_vacancies(scout, ashby_job, ages)

    scout.run()

    assert evaluated(scout) == [key(f"old{n:02}") for n in range(20, 0, -1)]
    left = [key(f"old{n:02}") for n in range(30, 20, -1)]
    statuses = scout.statuses()
    assert {k for k, status in statuses.items() if status == "carried_over"} == set(
        left
    )

    scout.evaluator.calls.clear()
    scout.clock.current += timedelta(hours=9)
    fresh = {f"new{n:02}": timedelta(minutes=n) for n in range(1, 16)}
    list_vacancies(scout, ashby_job, fresh)
    scout.run()

    assert evaluated(scout) == [*left, *(key(f"new{n:02}") for n in range(1, 11))]
    assert scout.statuses()[key("new11")] == "carried_over"


def test_a_vacancy_without_a_date_is_as_fresh_as_when_it_was_found(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    configure(scout, "max_candidates = 1")
    list_vacancies(scout, ashby_job, {})
    scout.run()

    list_vacancies(scout, ashby_job, {"dated": timedelta(hours=1), "undated": None})
    scout.run()

    assert evaluated(scout) == [key("undated")]


def test_a_carried_over_vacancy_that_grew_too_old_is_filtered(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    configure(scout, "max_candidates = 1")
    list_vacancies(
        scout, ashby_job, {"fresh": timedelta(hours=1), "old": timedelta(days=6)}
    )
    scout.run()
    assert scout.statuses()[key("old")] == "carried_over"

    scout.clock.current += timedelta(days=2)
    scout.run()

    assert scout.statuses()[key("old")] == "filtered"
    assert scout.vacancies()[key("old")].hard_condition == "max_age_days"
    assert evaluated(scout) == [key("fresh")]


# Stands in for a run of another process: holds the workspace's lock until it is killed.
OTHER_RUN = """
import sys, time
from pathlib import Path
from cv_job_scout.lock import run_lock
with run_lock(Path(sys.argv[1])):
    print("locked", flush=True)
    time.sleep(60)
"""


@pytest.fixture
def other_run(scout: Scout) -> Iterator[subprocess.Popen[str]]:
    lock_file = scout.folder / "data" / "run.lock"
    with subprocess.Popen(
        [sys.executable, "-c", OTHER_RUN, str(lock_file)],
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        assert process.stdout is not None
        assert process.stdout.readline() == "locked\n"
        yield process
        process.kill()


@pytest.mark.usefixtures("other_run")
def test_a_run_while_another_one_is_going_changes_nothing(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_command(scout) == 2

    assert "another run" in capsys.readouterr().err
    assert scout.boards.requested == []
    assert scout.telegram.payloads == []
    assert scout.runs() == []
    assert not (scout.folder / "logs").exists()


def test_the_lock_of_a_killed_run_does_not_block_the_next_one(
    scout: Scout, other_run: subprocess.Popen[str]
) -> None:
    other_run.kill()
    other_run.wait()

    assert run_command(scout) == 0


def test_a_run_lets_go_of_the_lock_when_it_ends(scout: Scout) -> None:
    assert run_command(scout) == 0
    assert run_command(scout) == 0


def test_a_batch_whose_answer_is_invalid_once_is_tried_again(scout: Scout) -> None:
    def invalid_at_first(_call: ModelCall, answer: dict[str, Any]) -> object:
        return answer if len(scout.evaluator.calls) > 1 else {"results": "none"}

    scout.evaluator.distort = invalid_at_first

    assert scout.run().failures == []

    assert len(scout.evaluator.keys("triage")) == 2
    assert set(scout.statuses().values()) == {"scored"}


def test_a_batch_whose_answer_is_invalid_twice_fails_alone(scout: Scout) -> None:
    configure(scout, "batch_size = 1")

    def invalid(call: ModelCall, answer: dict[str, Any]) -> object:
        is_broken = call.stage == "triage" and EU_PRODUCT in batch_keys(call)
        return {"results": []} if is_broken else answer

    scout.evaluator.distort = invalid

    assert scout.run().failures == [f"triage batch 3: no result for {EU_PRODUCT}"]

    assert scout.evaluator.keys("triage").count([EU_PRODUCT]) == 2
    assert scout.statuses() == {
        EU_FULLSTACK: "scored",
        NA_FULLSTACK: "scored",
        EU_PRODUCT: "new",
    }


def batch_keys(call: ModelCall) -> list[str]:
    return [vacancy["key"] for vacancy in batch_items(call)]


def test_a_model_call_that_times_out_is_tried_once_more(scout: Scout) -> None:
    configure(scout, "model_timeout = 1")
    starts = scout.folder / "starts"
    hanging = (
        "import pathlib, sys, time\n"
        "with pathlib.Path(sys.argv[1]).open('a') as starts: starts.write('x')\n"
        "time.sleep(60)"
    )
    claude = ClaudeEvaluator(
        cwd=scout.folder, command=(sys.executable, "-c", hanging, str(starts))
    )

    result = run(
        load_workspace(scout.folder), scout.boards.client(), claude, scout.clock
    )

    assert result.failures == ["triage batch 1: no answer in 1 seconds"]
    assert starts.read_text(encoding="utf-8") == "xx"
    assert set(scout.statuses().values()) == {"new"}


def test_batches_run_at_once_up_to_concurrency(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    configure(scout, "batch_size = 1", "concurrency = 3")
    list_vacancies(scout, ashby_job, {f"job{n}": timedelta(hours=n) for n in range(8)})
    lock = threading.Lock()
    going = {"triage": 0, "score": 0}
    most = {"triage": 0, "score": 0}

    def slow(call: ModelCall, answer: dict[str, Any]) -> object:
        with lock:
            going[call.stage] += 1
            most[call.stage] = max(most[call.stage], sum(going.values()))
        time.sleep(0.05)
        with lock:
            going[call.stage] -= 1
        return answer

    scout.evaluator.distort = slow

    assert scout.run().failures == []

    assert most == {"triage": 3, "score": 3}
    assert set(scout.statuses().values()) == {"scored"}


LIMIT = "You've hit your limit · resets 6pm"


def test_a_subscription_limit_stops_the_calls_and_the_digest_has_what_is_finished(
    scout: Scout,
) -> None:
    configure(scout, "batch_size = 1", "concurrency = 1")
    scout.evaluator.scores = {EU_FULLSTACK: 90}

    def limited(call: ModelCall, answer: dict[str, Any]) -> object:
        if call.stage == "score" and NA_FULLSTACK in batch_keys(call):
            raise SubscriptionLimitError(LIMIT)
        return answer

    scout.evaluator.distort = limited

    assert run_command(scout) == 1

    assert scout.evaluator.keys("score") == [[EU_FULLSTACK], [NA_FULLSTACK]]
    assert scout.statuses() == {
        EU_FULLSTACK: "notified",
        NA_FULLSTACK: "triaged",
        EU_PRODUCT: "triaged",
    }
    [message] = scout.telegram.texts
    assert message.startswith("<b>🟢 90 · ")


def test_a_subscription_limit_in_triage_leaves_the_scorer_uncalled(
    scout: Scout,
) -> None:
    configure(scout, "batch_size = 1", "concurrency = 1")

    def limited(call: ModelCall, answer: dict[str, Any]) -> object:
        if NA_FULLSTACK in batch_keys(call):
            raise SubscriptionLimitError(LIMIT)
        return answer

    scout.evaluator.distort = limited

    [failure] = scout.run().failures

    assert LIMIT in failure
    assert len(scout.evaluator.calls) == 2
    assert scout.statuses() == {
        EU_FULLSTACK: "triaged",
        NA_FULLSTACK: "new",
        EU_PRODUCT: "new",
    }


def test_calls_under_way_when_the_subscription_limit_hits_are_recorded(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    configure(scout, "batch_size = 1", "concurrency = 3")
    list_vacancies(scout, ashby_job, {f"job{n}": timedelta(hours=1) for n in range(6)})
    all_started = threading.Barrier(3)
    is_limit_hit = threading.Event()

    def limited(call: ModelCall, answer: dict[str, Any]) -> object:
        all_started.wait(timeout=10)
        if key("job1") in batch_keys(call):
            is_limit_hit.set()
            raise SubscriptionLimitError(LIMIT)
        is_limit_hit.wait(timeout=10)
        time.sleep(0.1)
        return answer

    scout.evaluator.distort = limited

    scout.run()

    assert len(scout.evaluator.calls) == 3
    assert [k for k, status in scout.statuses().items() if status == "triaged"] == [
        key("job0"),
        key("job2"),
    ]


def test_similar_vacancies_go_to_triage_in_one_batch(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    configure(scout, "batch_size = 2")
    list_vacancies(
        scout, ashby_job, {"a": timedelta(1), "b": timedelta(1), "c": timedelta(1)}
    )
    jobs = scout.boards.answers[LINEAR_BOARD]["jobs"]
    jobs[2]["title"] = jobs[0]["title"]

    scout.run()

    assert sorted(scout.evaluator.keys("triage")) == [[key("a"), key("c")], [key("b")]]


ACME = '[[board]]\nadapter = "ashby"\nslug = "acme"\ncompany = "Acme"\n'
ACME_BOARD = LINEAR_BOARD.replace("linear", "acme")


def add_acme(scout: Scout, answer: object) -> None:
    with (scout.folder / "sources.toml").open("a", encoding="utf-8") as sources:
        sources.write(ACME)
    scout.boards.answers[ACME_BOARD] = answer


def service_block(scout: Scout) -> list[str]:
    """The lines of the service block in the latest digest, empty if it has none."""
    _, _, block = digest_text(scout).partition("**⚙️ Service**\n")
    return block.splitlines()


def test_a_run_without_trouble_has_no_service_block(scout: Scout) -> None:
    scout.run()

    assert "⚙️" not in digest_text(scout)


def test_the_digest_has_the_good_source_s_vacancies_and_names_the_failed_one(
    scout: Scout,
) -> None:
    add_acme(scout, 503)
    scout.evaluator.scores = {EU_FULLSTACK: 90}

    assert run_command(scout) == 1

    assert "🟢 90" in digest_text(scout)
    assert service_block(scout) == ["- Source failed: ashby:acme: HTTP 503"]
    [message] = scout.telegram.texts
    assert message.startswith("<b>🟢 90 · ")
    assert message.endswith(
        "\n\n<b>⚙️ Service</b>\n- Source failed: ashby:acme: HTTP 503"
    )


def test_the_service_block_names_failed_batches_and_counts_what_is_carried_over(
    scout: Scout,
) -> None:
    configure(scout, "max_candidates = 1")
    scout.evaluator.distort = lambda _call, _answer: {"results": []}

    scout.run()

    assert digest_text(scout).startswith(
        "No new matches (0 reviewed)\n\n**⚙️ Service**\n"
    )
    assert service_block(scout) == [
        f"- Model call failed: triage batch 1: no result for {EU_PRODUCT}",
        "- Waiting for the next run: 3",
    ]


def test_the_service_block_says_that_the_subscription_limit_is_spent(
    scout: Scout,
) -> None:
    def limited(_call: ModelCall, _answer: object) -> object:
        raise SubscriptionLimitError(LIMIT)

    scout.evaluator.distort = limited

    scout.run()

    assert service_block(scout) == [
        f"- Model calls stopped: {LIMIT}",
        "- Waiting for the next run: 3",
    ]


# These runs have nothing for the digest, which is an alert of its own.
NO_EMPTY_DIGEST_ALERT = ("[alerts]", "empty_digest_runs = 100")

BROKEN = "- Source broken: ashby:acme: failed or listed nothing {} runs in a row"


def test_a_source_with_nothing_for_broken_after_runs_is_broken(scout: Scout) -> None:
    configure(scout, "broken_after = 3", *NO_EMPTY_DIGEST_ALERT)
    add_acme(scout, {"jobs": []})
    blocks = []
    for _ in range(4):
        # It is not a failure of the run.
        assert run_command(scout) == 0
        blocks.append(service_block(scout))

    assert blocks == [[], [], [BROKEN.format(3)], [BROKEN.format(4)]]


def test_errors_count_towards_broken_and_a_vacancy_ends_the_row(
    scout: Scout, ashby_job: dict[str, Any]
) -> None:
    configure(scout, "broken_after = 2", *NO_EMPTY_DIGEST_ALERT)
    failed = "- Source failed: ashby:acme: HTTP 503"
    add_acme(scout, {"jobs": []})
    blocks = []
    for answer in ({"jobs": []}, 503, {"jobs": [ashby_job]}, 503, {"jobs": []}):
        scout.boards.answers[ACME_BOARD] = answer
        scout.run()
        blocks.append(service_block(scout))

    broken = BROKEN.format(2)
    assert blocks == [[], [failed, broken], [], [failed], [broken]]


def test_a_source_that_the_run_does_not_poll_is_not_called_broken(
    scout: Scout,
) -> None:
    configure(scout, "broken_after = 1")
    add_acme(scout, {"jobs": []})
    with (scout.folder / "sources.toml").open("a", encoding="utf-8") as sources:
        sources.write('frequency = "daily"\n')

    scout.run()
    assert service_block(scout) == [BROKEN.format(1)]
    scout.run()
    assert service_block(scout) == []


def test_a_service_block_longer_than_a_message_is_split(scout: Scout) -> None:
    with (scout.folder / "sources.toml").open("a", encoding="utf-8") as sources:
        sources.writelines(ACME.replace("acme", f"acme-{n}") for n in range(150))

    run_command(scout)

    messages = scout.telegram.texts
    assert len(messages) > 1
    assert all(visible_length(message) <= 4096 for message in messages)
    assert sum(message.count("Source failed") for message in messages) == 150


def test_a_long_reason_is_cut_in_telegram(scout: Scout) -> None:
    def rambling(_call: ModelCall, _answer: object) -> object:
        raise EvaluationError("<oops> " * 2000)

    scout.evaluator.distort = rambling

    run_command(scout)

    [message] = scout.telegram.texts
    assert visible_length(message) <= 4096
    assert "&lt;oops&gt;" in message
