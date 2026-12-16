"""Domain types the modules pass to each other."""

from collections import Counter
from collections.abc import Iterable
from typing import Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    model_validator,
)

from cv_job_scout.usage import ModelUsage, sum_by_model

# The statuses are the run's queue (ADR 0003): a run picks up what earlier runs left in `new`, `carried_over`
# or `triaged`. The others are final, short of a relisting or a rescore.
VacancyStatus = Literal[
    "new",
    # Left over the cap of an earlier run, or dropped and then rescored.
    "carried_over",
    # Found by the source's first poll without a publication date, so there is no telling how old it is.
    "baseline",
    # Dropped by a hard condition.
    "filtered",
    "triaged_out",
    "duplicate",
    # Passed triage, not scored yet.
    "triaged",
    "scored",
    # Listed in a digest.
    "notified",
    # No longer on its board.
    "closed",
]

# Hard conditions, by their names in the candidate profile.
HardCondition = Literal[
    "max_age_days",
    "min_salary",
    "title_stop_words",
    "title_stop_stack",
    "company_stop_words",
    "workplace_types",
]

SalaryPeriod = Literal["month", "year"]

WorkplaceType = Literal["remote", "hybrid", "onsite"]


class Salary(BaseModel):
    """The salary range a source states. A range may be open on either side."""

    model_config = ConfigDict(frozen=True)

    min: float | None
    max: float | None
    currency: str
    period: SalaryPeriod


class Vacancy(BaseModel):
    """One position at one employer, as its source gives it."""

    model_config = ConfigDict(frozen=True)

    key: str
    source: str
    url: str
    # Empty when the source does not say: an HN comment may not name it.
    company: str
    title: str
    # The roles of a vacancy that offers several at once, as an HN comment may. Empty when the title is its one role.
    roles: tuple[str, ...] = ()
    location: str | None = None
    is_remote: bool | None = None
    workplace_type: str | None = None
    published_at: AwareDatetime | None = None
    text: str
    salary: Salary | None = None
    status: VacancyStatus = "new"
    # The hard condition that dropped the vacancy.
    hard_condition: HardCondition | None = None


class PostLink(BaseModel):
    """A link of a post that points to a vacancy."""

    model_config = ConfigDict(frozen=True)

    url: str
    # The role the link's text names, if it names one.
    title: str | None


class Post(BaseModel):
    """A post of a Telegram channel."""

    model_config = ConfigDict(frozen=True)

    key: str
    source: str
    url: str
    published_at: AwareDatetime | None
    # Each of the links is marked after its words: `[link 1]` is the first of them.
    text: str
    links: tuple[PostLink, ...]


class PostVacancy(BaseModel):
    """A vacancy the model found in a post."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    title: str = Field(min_length=1)
    # Empty when the post does not name it.
    company: str
    text: str = Field(min_length=1)
    # The number of the post's link to this vacancy.
    link: int | None = Field(ge=1)
    location: str | None
    is_remote: bool | None
    workplace_type: WorkplaceType | None
    salary: Salary | None


class PostResult(BaseModel):
    """The vacancies of one post."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    vacancies: list[PostVacancy]


class PostOutcome(BaseModel):
    """What a post gave once its links were read."""

    model_config = ConfigDict(frozen=True)

    vacancies: list[Vacancy]
    # Keys of the vacancies seen before, whose links were not read again.
    seen: list[str]
    unread_links: int


class PossibleDuplicate(BaseModel):
    """An earlier vacancy of the same company with a similar title, as triage sees it."""

    model_config = ConfigDict(frozen=True)

    key: str
    source: str
    company: str
    title: str
    url: str
    location: str | None
    # Triage's, once it has one.
    summary: str | None
    # Whole, when there is no summary. Neither is given for a vacancy of the same batch, which the message has in full.
    text: str | None


class DuplicateCheck(BaseModel):
    """Triage's comparison of a vacancy with one of its possible duplicates."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    decision: Literal["duplicate", "different", "unclear"]


class TriageResult(BaseModel):
    """Triage of one vacancy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    relevant: bool
    # The id of a rejection reason.
    reason: str | None
    summary: str = Field(min_length=1)
    # A possible duplicate left out is as good as unclear.
    duplicates: list[DuplicateCheck]

    @property
    def duplicate_of(self) -> str | None:
        """The key of the earlier vacancy."""
        return next(
            (check.key for check in self.duplicates if check.decision == "duplicate"),
            None,
        )

    @property
    def status(self) -> VacancyStatus:
        """Where the vacancy goes. A duplicate is one whether or not it is relevant."""
        if self.duplicate_of is not None:
            return "duplicate"
        return "triaged" if self.relevant else "triaged_out"

    @model_validator(mode="after")
    def checks_each_possible_duplicate_once(self) -> Self:
        counts = Counter(check.key for check in self.duplicates)
        if repeated := [key for key, count in counts.items() if count > 1]:
            raise ValueError(
                f"possible duplicates answered more than once: {', '.join(repeated)}"
            )
        return self

    @model_validator(mode="after")
    def has_a_reason_exactly_when_not_relevant(self) -> Self:
        if self.relevant and self.reason is not None:
            raise ValueError("a relevant vacancy must have no reason")
        if not self.relevant and self.reason is None:
            raise ValueError("a vacancy that is not relevant needs a reason")
        return self


class Rubric(BaseModel):
    """Points for how well the vacancy fits the candidate."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    stack: int = Field(ge=0, le=45)
    seniority: int = Field(ge=0, le=20)
    domain: int = Field(ge=0, le=15)
    conditions: int = Field(ge=0, le=20)

    @property
    def total(self) -> int:
        return self.stack + self.seniority + self.domain + self.conditions


class ScoreResult(BaseModel):
    """Scoring of one vacancy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    rubric: Rubric
    # The name of the recommended resume.
    resume: str
    rationale: str = Field(min_length=1)
    gaps: list[str]
    flags: list[str]

    @property
    def score(self) -> int:
        """0 to 100. The model is not asked for it: models add up unreliably."""
        return self.rubric.total


class ScoredVacancy(BaseModel):
    model_config = ConfigDict(frozen=True)

    vacancy: Vacancy
    result: ScoreResult


# failed: the run stopped on an error. abandoned: its process was killed, so when it ended is not known.
RunStatus = Literal["running", "done", "failed", "abandoned"]


class RunMetrics(BaseModel):
    """What a run did with its vacancies and what it spent. It adds up while the run goes."""

    # Vacancies that joined the queue: found for the first time, or changed since they were dropped.
    collected: int = 0
    # By the hard condition that dropped them. Those left by earlier runs are checked too.
    filtered: Counter[HardCondition] = Field(default_factory=Counter)
    # Everything triage decided on: duplicates, rejected and passed.
    triaged: int = 0
    duplicates: int = 0
    # By the id of the rejection reason.
    rejected: Counter[str] = Field(default_factory=Counter)
    passed: int = 0
    scored: int = 0
    # Listed in the digest.
    notified: int = 0
    # Added call by call, from several threads. Stored as one entry per model.
    usage: list[ModelUsage] = []

    @property
    def tokens(self) -> int:
        return sum(usage.total for usage in self.usage)

    @field_serializer("usage")
    def one_entry_per_model(self, usage: list[ModelUsage]) -> list[ModelUsage]:
        return sum_by_model(usage)

    def add_triage(self, results: Iterable[TriageResult]) -> None:
        for result in results:
            self.triaged += 1
            if result.status == "duplicate":
                self.duplicates += 1
            elif result.reason is not None:
                self.rejected[result.reason] += 1
            else:
                self.passed += 1


class Run(BaseModel):
    """One pass of the whole pipeline."""

    model_config = ConfigDict(frozen=True)

    id: int
    started_at: AwareDatetime
    finished_at: AwareDatetime | None
    status: RunStatus
    # None while the run is going, when it was killed, and for runs from before there were metrics.
    metrics: RunMetrics | None = None
