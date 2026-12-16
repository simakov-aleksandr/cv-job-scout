"""The port every model call goes through, and `claude -p` behind it (ADR 0001)."""

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

Stage = Literal["posts", "triage", "score"]


@dataclass(frozen=True)
class ModelCall:
    """One batch for one stage. The prompt and the schema are the same for every batch of a run's stage,
    which keeps prompt caching effective.
    """

    stage: Stage
    model: str
    system_prompt_file: Path
    # JSON Schema the answer must match.
    schema: dict[str, Any]
    # The vacancies or the posts, as JSON.
    batch: str
    # Seconds to answer in.
    timeout: float


class EvaluationError(Exception):
    """A model call gave no usable answer. The message is a short reason."""


class SubscriptionLimitError(EvaluationError):
    """The subscription's limit is spent, so further calls would fail too."""


class Evaluator(Protocol):
    def evaluate(self, call: ModelCall) -> object:
        """The model's answer as parsed JSON, not validated. Raises EvaluationError when there is none.

        Called from several threads at once.
        """
        ...


# How Claude Code says it: "You've hit your limit · resets 6pm", "5-hour limit reached", "You're out of usage
# credits". Not "Context limit reached", nor a busy server's "not your usage limit": those concern one call.
SUBSCRIPTION_LIMIT = re.compile(
    r"(hit|reached) your [^.]*\blimit\b|out of (extra )?usage|(?<!not your )usage limit"
    r"|(hour|session|weekly|spend) limit reached",
    re.IGNORECASE,
)


# Longest part of an unexpected output that goes into a failure's reason.
OUTPUT_EXCERPT = 300


@dataclass(frozen=True)
class ClaudeEvaluator:
    """Runs the candidate's own Claude Code as `claude -p`, without tools."""

    # The workspace: Claude Code must not pick up the instructions of whatever folder the run was started from.
    cwd: Path
    command: tuple[str, ...] = ("claude",)

    def evaluate(self, call: ModelCall) -> object:
        try:
            completed = subprocess.run(
                [*self.command, *arguments(call)],
                input=call.batch,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                cwd=self.cwd,
                timeout=call.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise EvaluationError(f"no answer in {call.timeout:g} seconds") from error
        except OSError as error:
            raise EvaluationError(
                f"cannot start claude, install Claude Code: {error}"
            ) from error
        return structured_output(completed)


def arguments(call: ModelCall) -> list[str]:
    return [
        "-p",
        "--model",
        call.model,
        "--system-prompt-file",
        str(call.system_prompt_file),
        "--tools",
        "",
        "--json-schema",
        json.dumps(call.schema),
        "--output-format",
        "json",
        "--no-session-persistence",
        "--strict-mcp-config",
    ]


def structured_output(completed: subprocess.CompletedProcess[str]) -> object:
    try:
        output = json.loads(completed.stdout)
    except ValueError:
        output = None
    if isinstance(output, dict) and output.get("is_error"):
        raise failed_call(
            str(output.get("result") or "claude reported an error without a reason")
        )
    if completed.returncode != 0:
        excerpt = (completed.stderr or completed.stdout).strip()[-OUTPUT_EXCERPT:]
        raise failed_call(f"claude exited with code {completed.returncode}: {excerpt}")
    if not isinstance(output, dict):
        raise EvaluationError(
            f"claude printed no JSON: {completed.stdout.strip()[:OUTPUT_EXCERPT]}"
        )
    if output.get("structured_output") is None:
        raise EvaluationError(
            f"no structured output: {str(output.get('result'))[:OUTPUT_EXCERPT]}"
        )
    return output["structured_output"]


def failed_call(reason: str) -> EvaluationError:
    is_limit = SUBSCRIPTION_LIMIT.search(reason)
    return SubscriptionLimitError(reason) if is_limit else EvaluationError(reason)
