import json
import sys
from pathlib import Path
from typing import Any

import pytest

from cv_job_scout.evaluator import ClaudeEvaluator, EvaluationError, ModelCall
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

    def evaluate(self, stdout: str, exit_code: int = 0) -> object:
        (self.folder / "stdout").write_text(stdout, encoding="utf-8")
        (self.folder / "exit-code").write_text(str(exit_code), encoding="utf-8")
        command = (sys.executable, str(self.folder / "claude.py"))
        call = ModelCall(
            "triage", "haiku", self.folder / "triage-prompt.md", SCHEMA, BATCH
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
    answer = claude.evaluate(json.dumps(recorded()))

    assert isinstance(answer, dict)
    assert [(result["key"], result["reason"]) for result in answer["results"]] == [
        ("ashby:acme:1", "other"),
        ("ashby:acme:2", None),
    ]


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


def test_a_missing_claude_is_named(tmp_path: Path) -> None:
    evaluator = ClaudeEvaluator(cwd=tmp_path, command=(str(tmp_path / "no-claude"),))

    with pytest.raises(EvaluationError, match="install Claude Code"):
        evaluator.evaluate(
            ModelCall("triage", "haiku", tmp_path / "triage-prompt.md", SCHEMA, BATCH)
        )
