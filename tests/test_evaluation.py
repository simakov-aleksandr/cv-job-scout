import json
from pathlib import Path
from typing import Any

import pytest

from cv_job_scout.evaluator import ModelCall, Stage
from tests.conftest import EU_FULLSTACK, EU_PRODUCT, NA_FULLSTACK, Scout


def test_passed_vacancies_are_scored_and_rejected_ones_are_not(scout: Scout) -> None:
    scout.evaluator.rejected = {NA_FULLSTACK: "requires_relocation"}

    assert scout.run().failures == []

    assert scout.evaluator.keys("triage") == [[EU_FULLSTACK, NA_FULLSTACK, EU_PRODUCT]]
    assert scout.evaluator.keys("score") == [[EU_FULLSTACK, EU_PRODUCT]]
    assert scout.statuses() == {
        EU_FULLSTACK: "scored",
        NA_FULLSTACK: "triaged_out",
        EU_PRODUCT: "scored",
    }


def test_vacancies_are_evaluated_in_batches_of_batch_size(scout: Scout) -> None:
    (scout.folder / "cv-job-scout.toml").write_text(
        "batch_size = 2\nconcurrency = 1\n", encoding="utf-8"
    )

    scout.run()

    assert scout.evaluator.keys("triage") == [
        [EU_FULLSTACK, NA_FULLSTACK],
        [EU_PRODUCT],
    ]
    assert scout.evaluator.keys("score") == [[EU_FULLSTACK, NA_FULLSTACK], [EU_PRODUCT]]


def test_a_failed_batch_leaves_the_results_of_the_others(scout: Scout) -> None:
    (scout.folder / "cv-job-scout.toml").write_text(
        "batch_size = 2\nconcurrency = 1\n", encoding="utf-8"
    )

    def without_first_result(call: ModelCall, answer: dict[str, Any]) -> object:
        return (
            {"results": answer["results"][1:]} if EU_FULLSTACK in call.batch else answer
        )

    scout.evaluator.distort = without_first_result

    result = scout.run()

    assert result.failures == [f"triage batch 1: no result for {EU_FULLSTACK}"]
    assert scout.statuses() == {
        EU_FULLSTACK: "new",
        NA_FULLSTACK: "new",
        EU_PRODUCT: "scored",
    }


def test_vacancies_whose_scoring_failed_are_scored_by_the_next_run_without_triage(
    scout: Scout,
) -> None:
    scout.evaluator.failing = {"score"}

    assert scout.run().failures == ["score batch 1: claude is down"]
    assert set(scout.statuses().values()) == {"triaged"}

    scout.evaluator.failing = set()
    scout.evaluator.calls.clear()
    scout.run()

    assert scout.evaluator.keys("triage") == []
    assert scout.evaluator.keys("score") == [[EU_FULLSTACK, NA_FULLSTACK, EU_PRODUCT]]
    assert set(scout.statuses().values()) == {"scored"}


def test_the_same_board_again_gives_nothing_to_evaluate(scout: Scout) -> None:
    scout.evaluator.rejected = {NA_FULLSTACK: "other"}
    scout.run()
    scout.evaluator.calls.clear()

    scout.run()

    assert scout.evaluator.calls == []


def test_the_schemas_allow_only_what_the_candidate_profile_declares(
    scout: Scout,
) -> None:
    scout.run()

    triage, score = scout.evaluator.calls
    assert result_fields(triage)["reason"]["enum"] == [
        "requires_relocation",
        "unwanted_domain",
        "other",
        "not_vacancy",
        None,
    ]
    assert result_fields(score)["resume"]["enum"] == ["fullstack-en", "ai-en"]
    # The total is computed in code.
    assert "score" not in result_fields(score)


def result_fields(call: ModelCall) -> dict[str, Any]:
    """The schema of one result in the call's answer."""
    item = call.schema["properties"]["results"]["items"]
    return call.schema["$defs"][item["$ref"].removeprefix("#/$defs/")]["properties"]


@pytest.mark.parametrize(
    ("stage", "change", "failure"),
    [
        ("triage", {"relevant": False}, "needs a reason"),
        ("triage", {"reason": "other"}, "must have no reason"),
        (
            "triage",
            {"relevant": False, "reason": "too_far"},
            "undeclared reason: 'too_far'",
        ),
        ("triage", {"relevant": False, "reason": ""}, "undeclared reason: ''"),
        ("triage", {"summary": ""}, "results.0.summary"),
        # Half of an emoji: no text that can be stored.
        ("triage", {"summary": "\ud83d"}, "results.0.summary"),
        (
            "triage",
            {"key": "ashby:linear:unknown"},
            "not in the batch: ashby:linear:unknown",
        ),
        ("triage", {"key": EU_PRODUCT}, f"more than one result for {EU_PRODUCT}"),
        ("score", {"key": NA_FULLSTACK}, f"not in the batch: {NA_FULLSTACK}"),
        ("score", {"resume": "backend-en"}, "undeclared resume: 'backend-en'"),
        (
            "score",
            {"rubric": {"stack": 46, "seniority": 0, "domain": 0, "conditions": 0}},
            "results.0.rubric.stack",
        ),
        ("score", {"score": 99}, "results.0.score"),
    ],
)
def test_an_invalid_answer_changes_nothing(
    scout: Scout, stage: Stage, change: dict[str, Any], failure: str
) -> None:
    scout.evaluator.rejected = {NA_FULLSTACK: "other"}

    def changed(call: ModelCall, answer: dict[str, Any]) -> object:
        if call.stage == stage:
            answer["results"][0] |= change
        return answer

    scout.evaluator.distort = changed

    failures = scout.run().failures

    assert len(failures) == 1
    assert failure in failures[0]
    assert scout.statuses()[EU_FULLSTACK] == ("new" if stage == "triage" else "triaged")


def test_the_models_get_the_packaged_prompt_then_the_candidate_profile_and_whole_resumes(
    scout: Scout,
) -> None:
    scout.run()

    for call in scout.evaluator.calls:
        prompt = call.system_prompt_file.read_text(encoding="utf-8")
        parts = [
            f"# {call.stage.capitalize()}",
            "Lisbon, Portugal. Remote within the EU",
            "The role requires moving to another country.",
            "Eight years of TypeScript and React.",
            "Built RAG pipelines in Python.",
        ]
        assert sorted(parts, key=prompt.index) == parts


def test_the_models_know_the_salary_floor_and_the_accepted_workplace_types(
    scout: Scout,
) -> None:
    with (scout.folder / "profile.toml").open("a", encoding="utf-8") as profile:
        profile.write(
            'min_salary = 60000\ncurrency = "EUR"\nperiod = "year"\nworkplace_types = ["remote", "hybrid"]\n'
        )

    scout.run()

    for call in scout.evaluator.calls:
        prompt = call.system_prompt_file.read_text(encoding="utf-8")
        assert "- salary floor: 60000 EUR per year\n" in prompt
        assert "- accepted workplace types: remote, hybrid\n" in prompt


def test_a_prompt_in_the_workspace_replaces_the_packaged_one(scout: Scout) -> None:
    (scout.folder / "prompts").mkdir()
    (scout.folder / "prompts" / "triage.md").write_text(
        "Drop everything.\n", encoding="utf-8"
    )

    scout.run()

    triage, score = (
        call.system_prompt_file.read_text(encoding="utf-8")
        for call in scout.evaluator.calls
    )
    assert triage.startswith("Drop everything.\n")
    assert "Eight years of TypeScript and React." in triage
    assert score.startswith("# Score")


def test_a_run_keeps_what_the_models_got_and_answered(scout: Scout) -> None:
    result = scout.run()

    run_dir = scout.folder / "data" / "runs" / str(result.run_id)
    assert sorted(path.name for path in run_dir.iterdir()) == [
        "posts-prompt.md",
        "score-01-input.json",
        "score-01-output.json",
        "score-prompt.md",
        "triage-01-input.json",
        "triage-01-output.json",
        "triage-prompt.md",
    ]
    vacancies = read_json(run_dir / "triage-01-input.json")["vacancies"]
    assert vacancies[0]["title"] == "Senior Fullstack Engineer"
    assert vacancies[0]["text"].startswith("At Linear, we're building")
    assert "status" not in vacancies[0]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
