import json
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from cv_job_scout.evaluator import EvaluationError, ModelAnswer, ModelCall, Stage
from cv_job_scout.models import Run, Vacancy
from cv_job_scout.pipeline import RunResult, run
from cv_job_scout.store import open_store
from cv_job_scout.usage import ModelUsage
from cv_job_scout.workspace import load_workspace

FIXTURES = Path(__file__).parent / "fixtures"

# The listed vacancies of `ashby_linear.json`, in its order.
EU_FULLSTACK = "ashby:linear:d3bc1ced-3ce4-4086-a050-555055dbb1ff"
NA_FULLSTACK = "ashby:linear:cd5ae036-0223-427a-b038-ba16ef9dcb32"
EU_PRODUCT = "ashby:linear:069c4628-88d7-4e4d-b393-c996fc7f3076"

LINEAR_BOARD = (
    "https://api.ashbyhq.com/posting-api/job-board/linear?includeCompensation=true"
)

BOT_TOKEN = "123:abc"  # noqa: S105 - not a real token
ENV = f"TELEGRAM_BOT_TOKEN={BOT_TOKEN}\nTELEGRAM_CHAT_ID=42\n"

PROFILE = """
[candidate]
level = ["Senior"]
stack = ["TypeScript", "React", "Python"]
geography = "Lisbon, Portugal. Remote within the EU"
unwanted_domains = ["gambling"]

[[resumes]]
name = "fullstack-en"
file = "resumes/fullstack-en.md"
language = "English"
roles = "Fullstack and product engineering"

[[resumes]]
name = "ai-en"
file = "resumes/ai-en.md"
language = "English"
roles = "Engineering of products built on LLMs"

[[rejection_reasons]]
id = "requires_relocation"
description = "The role requires moving to another country."

[[rejection_reasons]]
id = "unwanted_domain"
description = "The employer or the product is in an unwanted domain."

[hard_conditions]
max_age_days = 7
"""

SOURCES = """
[[board]]
adapter = "ashby"
slug = "linear"
company = "Linear"
"""


@dataclass
class Clock:
    current: datetime = datetime(2026, 10, 9, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.current


@dataclass
class FakeTelegram:
    """Records the payloads sent to the bot's chat.

    `error` is a description to refuse messages with, once `accepted` of them got through.
    """

    payloads: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    accepted: int = 0
    unreachable: bool = False

    def answer(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/bot{BOT_TOKEN}/sendMessage"
        if self.unreachable:
            raise httpx.ConnectError(f"no route to {request.url}", request=request)
        self.payloads.append(json.loads(request.content))
        if self.error and len(self.payloads) > self.accepted:
            return httpx.Response(400, json={"ok": False, "description": self.error})
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    @property
    def texts(self) -> list[str]:
        return [payload["text"] for payload in self.payloads]


@dataclass(frozen=True)
class Slow:
    """An answer whose server takes `pause` seconds before each of its `chunks`."""

    chunks: list[bytes]
    pause: float

    def answer(self, request: httpx.Request) -> httpx.Response:
        patience = request.extensions["timeout"]["read"]

        def body() -> Iterator[bytes]:
            for chunk in self.chunks:
                time.sleep(min(self.pause, patience))
                if self.pause > patience:
                    raise httpx.ReadTimeout("no answer", request=request)
                yield chunk

        return httpx.Response(200, content=body())


@dataclass
class FakeBoards:
    """Recorded answers by request URL: a JSON body, an XML or HTML text, a Slow answer, a whole response, or an HTTP
    status to fail with. Others are a 404.
    """

    answers: dict[str, Any] = field(default_factory=dict)
    telegram: FakeTelegram = field(default_factory=FakeTelegram)
    # The URLs requested so far.
    requested: list[str] = field(default_factory=list)

    def client(self) -> httpx.Client:
        def answer(request: httpx.Request) -> httpx.Response:
            if request.url.host == "api.telegram.org":
                return self.telegram.answer(request)
            self.requested.append(str(request.url))
            recorded = self.answers.get(str(request.url), 404)
            if isinstance(recorded, httpx.Response):
                return recorded
            if isinstance(recorded, int):
                return httpx.Response(recorded)
            if isinstance(recorded, Slow):
                return recorded.answer(request)
            if isinstance(recorded, str):
                return httpx.Response(200, text=recorded)
            return httpx.Response(200, json=recorded)

        return httpx.Client(transport=httpx.MockTransport(answer))


@dataclass
class FakeEvaluator:
    """Answers as the models would: every vacancy passes triage and scores 50 unless told otherwise.

    `posts` are the vacancies found in a post, by the post's key, none unless told otherwise.
    `decisions` are what triage says about a vacancy's possible duplicates, "different" unless told otherwise.
    `failing` stages raise as a broken `claude` does. `distort` changes an answer before it is returned.
    `tokens` is how many input tokens every call that gives an answer spends, see `model_usage`.
    """

    posts: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    rejected: dict[str, str] = field(default_factory=dict)
    decisions: dict[str, str] = field(default_factory=dict)
    scores: dict[str, int] = field(default_factory=dict)
    failing: set[Stage] = field(default_factory=set)
    distort: Callable[[ModelCall, dict[str, Any]], object] = lambda _call, answer: (
        answer
    )
    tokens: int = 0
    calls: list[ModelCall] = field(default_factory=list)

    def evaluate(self, call: ModelCall) -> ModelAnswer:
        self.calls.append(call)
        if call.stage in self.failing:
            raise EvaluationError("claude is down")
        result = {"posts": self.parse, "triage": self.triage, "score": self.score}[
            call.stage
        ]
        output = self.distort(
            call, {"results": [result(item) for item in batch_items(call)]}
        )
        return ModelAnswer(output, (model_usage(call.model, self.tokens),))

    def parse(self, post: dict[str, Any]) -> dict[str, object]:
        unstated = dict.fromkeys(
            ("link", "location", "is_remote", "workplace_type", "salary")
        )
        return {
            "key": post["key"],
            "vacancies": [
                unstated | vacancy for vacancy in self.posts.get(post["key"], [])
            ],
        }

    def triage(self, vacancy: dict[str, Any]) -> dict[str, object]:
        key = vacancy["key"]
        reason = self.rejected.get(key)
        return {
            "key": key,
            "relevant": reason is None,
            "reason": reason,
            "summary": f"Summary of {key}",
            "duplicates": [
                {
                    "key": possible["key"],
                    "decision": self.decisions.get(key, "different"),
                }
                for possible in vacancy["possible_duplicates"]
            ],
        }

    def score(self, vacancy: dict[str, Any]) -> dict[str, object]:
        key = vacancy["key"]
        return {
            "key": key,
            "rubric": rubric(self.scores.get(key, 50)),
            "resume": "fullstack-en",
            "rationale": f"Rationale of {key}",
            "gaps": [],
            "flags": [],
        }

    def keys(self, stage: Stage) -> list[list[str]]:
        """The vacancies, or the posts, of each call of the stage so far."""
        return [
            [item["key"] for item in batch_items(call)]
            for call in self.calls
            if call.stage == stage
        ]

    def offered(self) -> dict[str, list[dict[str, Any]]]:
        """The possible duplicates triage got with each vacancy, in the latest call that had it."""
        return {
            vacancy["key"]: vacancy["possible_duplicates"]
            for call in self.calls
            if call.stage == "triage"
            for vacancy in batch_items(call)
        }


def model_usage(model: str, tokens: int) -> ModelUsage:
    """Ten times `tokens` in all, with a different share of each kind."""
    return ModelUsage(
        model=model,
        input_tokens=tokens,
        output_tokens=2 * tokens,
        cache_read_tokens=3 * tokens,
        cache_creation_tokens=4 * tokens,
    )


def batch_items(call: ModelCall) -> list[dict[str, Any]]:
    """The vacancies of the batch, or its posts."""
    [items] = json.loads(call.batch).values()
    return items


def rubric(score: int) -> dict[str, int]:
    """Rubric components that add up to `score`."""
    components: dict[str, int] = {}
    for name, most in (
        ("stack", 45),
        ("seniority", 20),
        ("domain", 15),
        ("conditions", 20),
    ):
        components[name] = min(most, score)
        score -= components[name]
    return components


@dataclass
class Scout:
    """A workspace with fakes at its edges, and the state a run left in it."""

    folder: Path
    boards: FakeBoards
    evaluator: FakeEvaluator
    clock: Clock

    @property
    def telegram(self) -> FakeTelegram:
        return self.boards.telegram

    def run(self) -> RunResult:
        return run(
            load_workspace(self.folder),
            self.boards.client(),
            self.evaluator,
            self.clock,
        )

    def vacancies(self) -> dict[str, Vacancy]:
        with open_store(load_workspace(self.folder).db_path) as store:
            return {vacancy.key: vacancy for vacancy in store.vacancies()}

    def statuses(self) -> dict[str, str]:
        return {key: vacancy.status for key, vacancy in self.vacancies().items()}

    def runs(self) -> list[Run]:
        with open_store(load_workspace(self.folder).db_path) as store:
            return store.runs()


@pytest.fixture
def ashby_linear() -> dict[str, Any]:
    """Linear's recorded board: three listed vacancies and an unlisted one."""
    return json.loads((FIXTURES / "ashby_linear.json").read_text(encoding="utf-8"))


@pytest.fixture
def workspace_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "workspace"
    (folder / "resumes").mkdir(parents=True)
    files = {
        "cv-job-scout.toml": "",
        "profile.toml": PROFILE,
        "sources.toml": SOURCES,
        ".env": ENV,
        "resumes/fullstack-en.md": "# Resume\n\nEight years of TypeScript and React.\n",
        "resumes/ai-en.md": "# Resume\n\nBuilt RAG pipelines in Python.\n",
    }
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    return folder


@pytest.fixture
def scout(workspace_folder: Path, ashby_linear: dict[str, Any]) -> Scout:
    return Scout(
        workspace_folder,
        FakeBoards({LINEAR_BOARD: ashby_linear}),
        FakeEvaluator(),
        Clock(),
    )
