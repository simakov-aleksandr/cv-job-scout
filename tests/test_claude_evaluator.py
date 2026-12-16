import json
import sys
from pathlib import Path
from typing import Any

import pytest

from cv_job_scout.evaluator import (
    ClaudeEvaluator,
    EvaluationError,
    ModelAnswer,
    ModelCall,
    SubscriptionLimitError,
)
from cv_job_scout.usage import ModelUsage
from tests.conftest import FIXTURES

# Stands in for the `claude` binary: writes down how it was called and answers with the recorded output.
STUB = """
import json, pathlib, sys
here = pathlib.Path(__file__).parent
called = {"arguments": sys.argv[1:], "stdin": sys.stdin.buffer.read().decode("utf-8"), "cwd": str(pathlib.Path.cwd())}
(here / "called.json").write_text(json.dumps(called), encoding="utf-8")
sys.stdout.buffer.write((here / "stdout").read_bytes())
sys.exit(int((here / "exit-code").read_text()))
"""

SCHEMA = {"type": "object", "properties": {"results": {"type": "array"}}}
BATCH = '{"vacancies": [{"key": "ashby:acme:1", "title": "Développeur — React"}]}'


class StubClaude:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        (folder / "claude.py").write_text(STUB, encoding="utf-8")

    def evaluate(self, stdout: str, exit_code: int = 0) -> ModelAnswer:
        (self.folder / "stdout").write_text(stdout, encoding="utf-8")
        (self.folder / "exit-code").write_text(str(exit_code), encoding="utf-8")
        command = (sys.executable, str(self.folder / "claude.py"))
        call = ModelCall(
            "triage", "haiku", self.folder / "triage-prompt.md", SCHEMA, BATCH, 30
        )
        return ClaudeEvaluator(cwd=self.folder, command=command).evaluate(call)

    def called(self) -> dict[str, Any]:
        return json.loads((self.folder / "called.json").read_text(encoding="utf-8"))


@pytest.fixture
def claude(tmp_path: Path) -> StubClaude:
    return StubClaude(tmp_path)


def recorded() -> dict[str, Any]:
    """What `claude -p --output-format json` printed for a batch of two vacancies."""
    return json.loads(
        (FIXTURES / "claude_structured_output.json").read_text(encoding="utf-8")
    )


def test_claude_gets_the_documented_arguments_and_the_batch_on_stdin(
    claude: StubClaude,
) -> None:
    claude.evaluate(json.dumps(recorded()))

    called = claude.called()
    arguments = called["arguments"]
    schema = arguments.pop(arguments.index("--json-schema") + 1)
    assert arguments == [
        "-p",
        "--model",
        "haiku",
        "--system-prompt-file",
        str(claude.folder / "triage-prompt.md"),
        "--tools",
        "",
        "--json-schema",
        "--output-format",
        "json",
        "--no-session-persistence",
        "--strict-mcp-config",
    ]
    assert json.loads(schema) == SCHEMA
    assert called["stdin"] == BATCH
    assert Path(called["cwd"]).samefile(claude.folder)


def test_the_answer_is_the_structured_output(claude: StubClaude) -> None:
    answer = claude.evaluate(json.dumps(recorded())).output

    assert isinstance(answer, dict)
    assert [(result["key"], result["reason"]) for result in answer["results"]] == [
        ("ashby:acme:1", "other"),
        ("ashby:acme:2", None),
    ]


# As in the recorded output.
HAIKU = ModelUsage(
    model="claude-haiku-5-5",
    input_tokens=2,
    output_tokens=454,
    cache_read_tokens=0,
    cache_creation_tokens=2806,
)


def test_the_answer_comes_with_the_tokens_each_model_spent(claude: StubClaude) -> None:
    output = recorded()
    output["modelUsage"]["claude-sonnet-5-5"] = {
        "inputTokens": 10,
        "outputTokens": 20,
        "cacheReadInputTokens": 30,
        "cacheCreationInputTokens": 40,
    }

    answer = claude.evaluate(json.dumps(output))

    sonnet = ModelUsage(
        model="claude-sonnet-5-5",
        input_tokens=10,
        output_tokens=20,
        cache_read_tokens=30,
        cache_creation_tokens=40,
    )
    assert answer.usage == (HAIKU, sonnet)
    assert (HAIKU.total, sonnet.total) == (3262, 100)


@pytest.mark.parametrize(
    "change", [{"is_error": True, "result": "Overloaded"}, {"structured_output": None}]
)
def test_a_failed_call_tells_the_tokens_it_spent(
    claude: StubClaude, change: dict[str, Any]
) -> None:
    with pytest.raises(EvaluationError) as raised:
        claude.evaluate(json.dumps(recorded() | change))

    assert raised.value.usage == (HAIKU,)


@pytest.mark.parametrize("usage", [None, [], {"claude-haiku-5-5": {"inputTokens": 2}}])
def test_an_answer_whose_usage_cannot_be_read_is_still_an_answer(
    claude: StubClaude, usage: object
) -> None:
    answer = claude.evaluate(json.dumps(recorded() | {"modelUsage": usage}))

    assert answer.output == recorded()["structured_output"]
    assert answer.usage == ()


@pytest.mark.parametrize(
    ("stdout", "exit_code", "reason"),
    [
        (
            json.dumps(
                {
                    "type": "result",
                    "is_error": True,
                    "result": "There's an issue with the selected model",
                }
            ),
            1,
            "There's an issue with the selected model",
        ),
        ("Segmentation fault", 139, "claude exited with code 139: Segmentation fault"),
        ("", 0, "claude printed no JSON"),
        (
            json.dumps({"type": "result", "is_error": False, "result": "Sure!"}),
            0,
            "no structured output",
        ),
    ],
)
def test_an_unusable_output_fails_the_call_with_its_reason(
    claude: StubClaude, stdout: str, exit_code: int, reason: str
) -> None:
    with pytest.raises(EvaluationError, match=reason):
        claude.evaluate(stdout, exit_code)


@pytest.mark.parametrize(
    "message",
    [
        "You've hit your limit · resets 6pm",
        "You've hit your weekly limit · resets Oct 12, 9am",
        "5-hour limit reached ∙ resets 3pm",
        "Claude AI usage limit reached|1760000000",
        "You've hit your monthly spend limit · /usage-credits to raise it",
        "You've reached your Fable limit for this week",
        "You're out of usage credits · /usage-credits to buy more",
        "You're out of extra usage",
    ],
)
@pytest.mark.parametrize("as_json", [True, False])
def test_a_spent_subscription_is_told_apart(
    claude: StubClaude, message: str, as_json: bool
) -> None:
    output = {"type": "result", "is_error": True, "result": message}

    with pytest.raises(SubscriptionLimitError) as raised:
        claude.evaluate(json.dumps(output) if as_json else message, 1)

    assert message in str(raised.value)


@pytest.mark.parametrize(
    "message",
    [
        "Server is temporarily limiting requests (not your usage limit)",
        "Context limit reached · /compact or /clear to continue",
    ],
)
def test_another_limit_is_no_spent_subscription(
    claude: StubClaude, message: str
) -> None:
    output = {"is_error": True, "result": message}

    with pytest.raises(EvaluationError) as raised:
        claude.evaluate(json.dumps(output), 1)

    assert not isinstance(raised.value, SubscriptionLimitError)


def test_a_missing_claude_is_named(tmp_path: Path) -> None:
    evaluator = ClaudeEvaluator(cwd=tmp_path, command=(str(tmp_path / "no-claude"),))

    with pytest.raises(EvaluationError, match="install Claude Code"):
        evaluator.evaluate(
            ModelCall(
                "triage", "haiku", tmp_path / "triage-prompt.md", SCHEMA, BATCH, 30
            )
        )
