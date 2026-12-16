"""The port every model call goes through, and `claude -p` behind it (ADR 0001)."""

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from cv_job_scout.usage import ModelUsage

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


@dataclass(frozen=True)
class ModelAnswer:
    # Parsed JSON, not validated.
    output: object
    # By model: Claude Code may use a second one for its own needs.
    usage: tuple[ModelUsage, ...] = ()


class EvaluationError(Exception):
    """A model call gave no usable answer. The message is a short reason."""

    def __init__(self, reason: str, usage: tuple[ModelUsage, ...] = ()) -> None:
        super().__init__(reason)
        # What the call spent all the same, as far as it is known.
        self.usage = usage


class SubscriptionLimitError(EvaluationError):
    """The subscription's limit is spent, so further calls would fail too."""


class Evaluator(Protocol):
    def evaluate(self, call: ModelCall) -> ModelAnswer:
        """Raises EvaluationError when there is no answer.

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

    def evaluate(self, call: ModelCall) -> ModelAnswer:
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
        return model_answer(completed)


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


def model_answer(completed: subprocess.CompletedProcess[str]) -> ModelAnswer:
    try:
        output = json.loads(completed.stdout)
    except ValueError:
        output = None
    usage = usage_of(output)
    if isinstance(output, dict) and output.get("is_error"):
        reason = output.get("result") or "claude reported an error without a reason"
        raise failed_call(str(reason), usage)
    if completed.returncode != 0:
        excerpt = (completed.stderr or completed.stdout).strip()[-OUTPUT_EXCERPT:]
        raise failed_call(
            f"claude exited with code {completed.returncode}: {excerpt}", usage
        )
    if not isinstance(output, dict):
        raise EvaluationError(
            f"claude printed no JSON: {completed.stdout.strip()[:OUTPUT_EXCERPT]}"
        )
    if output.get("structured_output") is None:
        raise EvaluationError(
            f"no structured output: {str(output.get('result'))[:OUTPUT_EXCERPT]}", usage
        )
    return ModelAnswer(output["structured_output"], usage)


def usage_of(output: Any) -> tuple[ModelUsage, ...]:
    """Empty when the output does not say it in the form we know: an answer is not lost over its metrics."""
    try:
        return tuple(
            ModelUsage(
                model=model,
                input_tokens=usage["inputTokens"],
                output_tokens=usage["outputTokens"],
                cache_read_tokens=usage.get("cacheReadInputTokens", 0),
                cache_creation_tokens=usage.get("cacheCreationInputTokens", 0),
            )
            for model, usage in output["modelUsage"].items()
        )
    except AttributeError, KeyError, TypeError, ValueError:
        return ()


def failed_call(reason: str, usage: tuple[ModelUsage, ...]) -> EvaluationError:
    is_limit = SUBSCRIPTION_LIMIT.search(reason)
    return (SubscriptionLimitError if is_limit else EvaluationError)(reason, usage)
