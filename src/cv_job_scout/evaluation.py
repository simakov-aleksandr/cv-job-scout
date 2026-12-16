"""Evaluates batches of vacancies and parses batches of posts: builds each model call from the workspace and checks what comes back."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from cv_job_scout.evaluator import EvaluationError, Evaluator, ModelCall, Stage
from cv_job_scout.models import (
    PossibleDuplicate,
    Post,
    PostResult,
    ScoreResult,
    TriageResult,
    Vacancy,
)
from cv_job_scout.usage import ModelUsage
from cv_job_scout.validation import problems
from cv_job_scout.workspace import Workspace

# What the models see of a vacancy.
VACANCY_FIELDS = {
    "key",
    "title",
    "company",
    "location",
    "is_remote",
    "workplace_type",
    "published_at",
    "salary",
    "text",
}


class Answer[Result: BaseModel](BaseModel, extra="forbid"):
    results: list[Result]


class Evaluation:
    """The model calls of one run. `run_dir` keeps the prompts, and the input and output of every call.
    `spent` gets the tokens of every call that told them, whether or not its answer was valid.

    Every stage raises EvaluationError when the batch got no valid answer. An answer is taken whole or not at all.
    `name` is the call's own: its files are named after it. Calls may run in several threads at once.
    """

    def __init__(
        self,
        workspace: Workspace,
        evaluator: Evaluator,
        run_dir: Path,
        spent: list[ModelUsage],
    ) -> None:
        self._workspace = workspace
        self._evaluator = evaluator
        self._run_dir = run_dir
        self._spent = spent
        self._reasons = [
            reason.id for reason in workspace.profile.all_rejection_reasons
        ]
        self._resumes = [resume.name for resume in workspace.profile.resumes]
        run_dir.mkdir(parents=True, exist_ok=True)
        stages: tuple[Stage, ...] = ("posts", "triage", "score")
        for stage in stages:
            self._prompt_file(stage).write_text(
                system_prompt(workspace, stage), encoding="utf-8"
            )

    def parse_posts(self, name: str, posts: Sequence[Post]) -> list[PostResult]:
        shown = [
            {
                "key": post.key,
                "text": post.text,
                "links": [
                    {"number": number, "title": link.title}
                    for number, link in enumerate(post.links, start=1)
                ],
            }
            for post in posts
        ]
        answer = Answer[PostResult]
        model = self._workspace.settings.models.posts
        schema = answer.model_json_schema()
        results = self._call("posts", name, model, schema, answer, shown)
        check_links(results, posts)
        return results

    def triage(
        self,
        name: str,
        vacancies: Sequence[Vacancy],
        possible_duplicates: Mapping[str, Sequence[PossibleDuplicate]],
    ) -> list[TriageResult]:
        """`possible_duplicates` are by the key of the vacancy they are offered for."""
        shown = [
            shown_fields(vacancy)
            | {
                "possible_duplicates": [
                    possible.model_dump(mode="json")
                    for possible in possible_duplicates[vacancy.key]
                ]
            }
            for vacancy in vacancies
        ]
        answer = Answer[TriageResult]
        schema = answer_schema(answer, "reason", [*self._reasons, None])
        model = self._workspace.settings.models.triage
        results = self._call("triage", name, model, schema, answer, shown)
        reasons = [result.reason for result in results if result.reason is not None]
        check_declared("reason", reasons, self._reasons)
        check_offered(results, possible_duplicates)
        return results

    def score(self, name: str, vacancies: Sequence[Vacancy]) -> list[ScoreResult]:
        shown = [shown_fields(vacancy) for vacancy in vacancies]
        answer = Answer[ScoreResult]
        schema = answer_schema(answer, "resume", self._resumes)
        model = self._workspace.settings.models.score
        results = self._call("score", name, model, schema, answer, shown)
        check_declared("resume", [result.resume for result in results], self._resumes)
        return results

    def _prompt_file(self, stage: Stage) -> Path:
        return self._run_dir / f"{stage}-prompt.md"

    def _call[Result: (PostResult, TriageResult, ScoreResult)](
        self,
        stage: Stage,
        name: str,
        model: str,
        schema: dict[str, Any],
        answer_type: type[Answer[Result]],
        items: Sequence[dict[str, Any]],
    ) -> list[Result]:
        batch = to_json({"posts" if stage == "posts" else "vacancies": items})
        self._keep(f"{name}-input.json", batch)
        timeout = self._workspace.settings.model_timeout
        call = ModelCall(stage, model, self._prompt_file(stage), schema, batch, timeout)
        try:
            answer = self._evaluator.evaluate(call)
        except EvaluationError as error:
            self._spent.extend(error.usage)
            raise
        self._spent.extend(answer.usage)
        self._keep(f"{name}-output.json", to_json(answer.output))
        try:
            results = answer_type.model_validate(answer.output).results
        except ValidationError as error:
            raise EvaluationError("; ".join(problems(error))) from error
        check_keys([r.key for r in results], [item["key"] for item in items])
        return results

    def _keep(self, name: str, text: str) -> None:
        # A model may answer with half of an emoji, which is no valid UTF-8 and is still worth keeping.
        path = self._run_dir / name
        path.write_text(text, encoding="utf-8", errors="backslashreplace")


def shown_fields(vacancy: Vacancy) -> dict[str, Any]:
    return vacancy.model_dump(mode="json", include=VACANCY_FIELDS)


def system_prompt(workspace: Workspace, stage: Stage) -> str:
    """The stage's instructions, then the candidate profile and every resume in full (ADR 0004).

    Parsing posts is the same for every candidate and takes the instructions alone.
    """
    if stage == "posts":
        return workspace.prompt(stage)
    profile = workspace.profile
    conditions = profile.hard_conditions
    facts = profile.candidate.model_dump(exclude_defaults=True)
    # Code checks these only where the source states them in a field. The models can judge them from the text.
    if conditions.min_salary is not None:
        facts["salary_floor"] = (
            f"{conditions.min_salary:.10g} {conditions.currency} per {conditions.period}"
        )
    if conditions.workplace_types:
        facts["accepted_workplace_types"] = conditions.workplace_types
    sections = [
        workspace.prompt(stage).strip(),
        "# Candidate profile",
        "\n".join(
            f"- {field.replace('_', ' ')}: {as_text(value)}"
            for field, value in facts.items()
        ),
        "# Rejection reasons",
        "\n".join(
            f"- `{reason.id}`: {reason.description}"
            for reason in profile.all_rejection_reasons
        ),
        "# Resumes",
    ]
    for resume in profile.resumes:
        text = workspace.resume_texts[resume.name].strip()
        sections += [
            f'<resume name="{resume.name}" language="{resume.language}" roles="{resume.roles}">\n{text}\n</resume>'
        ]
    return "\n\n".join(sections) + "\n"


def as_text(value: object) -> str:
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def answer_schema(
    answer_type: type[BaseModel], field: str, allowed: Sequence[str | None]
) -> dict[str, Any]:
    """JSON Schema of a stage's answer, with `field` of each result narrowed to `allowed`."""
    schema = answer_type.model_json_schema()
    result = schema["properties"]["results"]["items"]["$ref"].rpartition("/")[2]
    schema["$defs"][result]["properties"][field] = {"enum": list(allowed)}
    return schema


def check_declared(field: str, named: list[str], declared: list[str]) -> None:
    if undeclared := sorted(set(named) - set(declared)):
        raise EvaluationError(f"undeclared {field}: {', '.join(map(repr, undeclared))}")


def check_offered(
    results: Sequence[TriageResult],
    possible_duplicates: Mapping[str, Sequence[PossibleDuplicate]],
) -> None:
    """Triage decides only on the possible duplicates it got with the vacancy."""
    wrong = [
        f"not a possible duplicate of {result.key}: {check.key}"
        for result in results
        for check in result.duplicates
        if check.key not in {p.key for p in possible_duplicates[result.key]}
    ]
    if wrong:
        raise EvaluationError("; ".join(wrong))


def check_links(results: Sequence[PostResult], posts: Sequence[Post]) -> None:
    """The model names only the links its posts have."""
    link_counts = {post.key: len(post.links) for post in posts}
    wrong = [
        f"{result.key} has no link {vacancy.link}"
        for result in results
        for vacancy in result.vacancies
        if vacancy.link and vacancy.link > link_counts[result.key]
    ]
    if wrong:
        raise EvaluationError("; ".join(wrong))


def check_keys(answered: list[str], batch: list[str]) -> None:
    """Every vacancy or post of the batch has exactly one result, and nothing else has any."""
    wrong = [
        f"more than one result for {key}"
        for key, count in Counter(answered).items()
        if count > 1
    ]
    wrong += [
        f"not in the batch: {key}"
        for key in dict.fromkeys(answered)
        if key not in batch
    ]
    wrong += [f"no result for {key}" for key in batch if key not in answered]
    if wrong:
        raise EvaluationError("; ".join(wrong))


def to_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)
