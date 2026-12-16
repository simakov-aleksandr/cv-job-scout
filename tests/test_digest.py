from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from cv_job_scout.store import open_store
from cv_job_scout.workspace import load_workspace
from tests.conftest import EU_FULLSTACK, EU_PRODUCT, NA_FULLSTACK, Scout


def digest_text(scout: Scout) -> str:
    """The digest of the latest run."""
    return latest_digest(scout).read_text(encoding="utf-8")


def latest_digest(scout: Scout) -> Path:
    [path] = (scout.folder / "digests").glob(f"*-run-{scout.runs()[-1].id}.md")
    return path


def test_the_digest_lists_vacancies_from_the_threshold_up_best_first(
    scout: Scout,
) -> None:
    scout.evaluator.scores = {EU_FULLSTACK: 70, NA_FULLSTACK: 69, EU_PRODUCT: 88}

    def with_details(_call: object, answer: dict[str, Any]) -> object:
        for result in answer["results"]:
            if result["key"] == EU_PRODUCT and "flags" in result:
                result |= {
                    "resume": "ai-en",
                    "flags": ["Salary not stated", "Check the region"],
                }
        return answer

    scout.evaluator.distort = with_details

    result = scout.run()

    assert result.digest_file == latest_digest(scout)
    assert digest_text(scout) == (
        "**🟢 88 · [Senior Product Engineer]"
        "(https://jobs.ashbyhq.com/linear/069c4628-88d7-4e4d-b393-c996fc7f3076) — Linear**\n"
        "📄 Resume: ai-en\n"
        f"🎯 Why: Rationale of {EU_PRODUCT}\n"
        "🚩 Flags: Salary not stated; Check the region\n"
        "\n"
        "**🟡 70 · [Senior Fullstack Engineer]"
        "(https://jobs.ashbyhq.com/linear/d3bc1ced-3ce4-4086-a050-555055dbb1ff) — Linear**\n"
        "📄 Resume: fullstack-en\n"
        f"🎯 Why: Rationale of {EU_FULLSTACK}\n"
        "\n"
        "1 more below threshold\n"
    )
    assert scout.statuses() == {
        EU_FULLSTACK: "notified",
        NA_FULLSTACK: "scored",
        EU_PRODUCT: "notified",
    }


def test_the_digest_says_when_nothing_reached_the_threshold(scout: Scout) -> None:
    scout.evaluator.rejected = {NA_FULLSTACK: "other"}

    scout.run()

    assert digest_text(scout) == "No new matches (3 reviewed)\n"


def test_vacancies_over_max_items_are_counted_not_listed(scout: Scout) -> None:
    (scout.folder / "cv-job-scout.toml").write_text(
        "[digest]\nthreshold = 40\nmax_items = 1\n", encoding="utf-8"
    )
    scout.evaluator.scores = {EU_FULLSTACK: 41, NA_FULLSTACK: 43, EU_PRODUCT: 42}

    scout.run()

    text = digest_text(scout)
    assert text.startswith("**🟡 43 · ")
    assert text.endswith("\n\n2 more not shown\n")
    assert scout.statuses() == {
        EU_FULLSTACK: "scored",
        NA_FULLSTACK: "notified",
        EU_PRODUCT: "scored",
    }


def test_markdown_in_a_title_is_escaped(
    scout: Scout, ashby_linear: dict[str, Any]
) -> None:
    ashby_linear["jobs"] = [
        ashby_linear["jobs"][0]
        | {"title": "Engineer [React]\n<Core>*", "jobUrl": "https://example.com/a (b)"}
    ]
    scout.evaluator.scores = {EU_FULLSTACK: 90}

    scout.run()

    assert digest_text(scout).startswith(
        "**🟢 90 · [Engineer \\[React\\] \\<Core>\\*](https://example.com/a%20%28b%29) — Linear**\n"
    )


def test_each_run_is_recorded_with_its_start_end_and_status(scout: Scout) -> None:
    started = scout.clock.current

    def takes_a_minute(_call: object, answer: object) -> object:
        scout.clock.current += timedelta(minutes=1)
        return answer

    scout.evaluator.distort = takes_a_minute

    scout.run()

    [run] = scout.runs()
    assert (run.status, run.started_at) == ("done", started)
    # One triage call and one scoring call.
    assert run.finished_at == datetime(2026, 10, 9, 9, 2, tzinfo=UTC)


def test_a_run_that_was_killed_is_abandoned_once_the_next_one_starts(
    scout: Scout,
) -> None:
    # A killed process gets no chance to close its run.
    with open_store(load_workspace(scout.folder).db_path) as store:
        store.open_run(scout.clock())

    scout.run()

    killed, next_run = scout.runs()
    assert (killed.status, killed.finished_at) == ("abandoned", None)
    assert next_run.status == "done"


def test_scores_of_a_run_that_died_before_its_digest_get_into_the_next_one(
    scout: Scout,
) -> None:
    (scout.folder / "cv-job-scout.toml").write_text(
        "batch_size = 2\nconcurrency = 1\n", encoding="utf-8"
    )
    scout.evaluator.scores = {EU_FULLSTACK: 90}

    def dies_on_the_second_score(call: Any, answer: object) -> object:
        if call.stage == "score" and EU_PRODUCT in call.batch:
            raise KeyboardInterrupt
        return answer

    scout.evaluator.distort = dies_on_the_second_score
    with pytest.raises(KeyboardInterrupt):
        scout.run()
    assert scout.runs()[0].status == "failed"
    assert scout.statuses()[EU_FULLSTACK] == "scored"

    scout.evaluator.distort = lambda _call, answer: answer
    scout.run()

    assert "🟢 90" in digest_text(scout)
    assert scout.statuses()[EU_FULLSTACK] == "notified"

    # A digest that was archived is not repeated.
    scout.run()
    assert digest_text(scout) == "No new matches (0 reviewed)\n"
