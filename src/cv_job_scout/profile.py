"""Candidate profile, the workspace's `profile.toml`: everything the engine knows about the candidate."""

from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from cv_job_scout.models import SalaryPeriod, WorkplaceType
from cv_job_scout.validation import check_listed_once

# A code such as EUR, not a symbol, in either case.
CurrencyCode = Annotated[
    str, StringConstraints(to_upper=True, pattern=r"^[A-Za-z]{3,4}$")
]
# A word or a phrase. An empty one would match everything.
Phrase = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PositiveAmount = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class Candidate(BaseModel):
    """What the models read to judge fit. Code checks none of it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    level: list[str] = Field(min_length=1)
    stack: list[str] = Field(min_length=1)
    geography: str = Field(min_length=1)
    experience_years: int | None = Field(default=None, ge=0)
    domains: list[str] = []
    timezones: list[str] = []
    employment: list[str] = []
    unwanted_domains: list[str] = []


class Resume(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    # Relative to the workspace.
    file: str = Field(min_length=1)
    language: str = Field(min_length=1)
    # What roles the resume is for, in the candidate's own words.
    roles: str = Field(min_length=1)


class RejectionReason(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    description: str = Field(min_length=1)


# Reasons every candidate has without declaring them.
BUILT_IN_REASONS = (
    RejectionReason(
        id="other",
        description="Clearly does not fit the candidate, and no other reason covers why.",
    ),
    RejectionReason(
        id="not_vacancy",
        description="The text is not a vacancy at all, for example a comment from someone looking for work.",
    ),
)


class HardConditions(BaseModel):
    """Rules that drop a vacancy before any model sees it. A rule left out is not checked."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_age_days: int | None = Field(default=None, gt=0)
    # The salary floor, per `period` in `currency`.
    min_salary: PositiveAmount | None = None
    currency: CurrencyCode | None = None
    period: SalaryPeriod | None = None
    # How much converted salaries are raised before the comparison, so that an outdated rate alone drops nothing.
    currency_margin: float = Field(default=0, ge=0, lt=1)
    title_stop_words: list[Phrase] = []
    # Stack that drops the vacancy, unless the title names a wanted one too.
    title_stop_stack: list[Phrase] = []
    title_wanted_stack: list[Phrase] = []
    company_stop_words: list[Phrase] = []
    # The types the candidate accepts. Empty: any.
    workplace_types: list[WorkplaceType] = []

    @model_validator(mode="after")
    def salary_floor_is_complete(self) -> Self:
        parts = {
            "min_salary": self.min_salary,
            "currency": self.currency,
            "period": self.period,
        }
        missing = [name for name, value in parts.items() if value is None]
        if 0 < len(missing) < len(parts):
            raise ValueError(
                f"min_salary, currency and period go together, missing: {', '.join(missing)}"
            )
        return self


class CandidateProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate: Candidate
    resumes: list[Resume] = Field(min_length=1)
    rejection_reasons: list[RejectionReason] = []
    hard_conditions: HardConditions = HardConditions()
    # Units of the salary floor's currency for one unit of another.
    currency_rates: dict[CurrencyCode, PositiveAmount] = {}

    @field_validator("resumes")
    @classmethod
    def each_resume_has_its_own_name(cls, resumes: list[Resume]) -> list[Resume]:
        check_listed_once([resume.name for resume in resumes])
        return resumes

    @field_validator("rejection_reasons")
    @classmethod
    def each_reason_has_its_own_id(
        cls, reasons: list[RejectionReason]
    ) -> list[RejectionReason]:
        declared = {reason.id for reason in reasons}
        if reserved := [r.id for r in BUILT_IN_REASONS if r.id in declared]:
            raise ValueError(f"built in, must not be declared: {', '.join(reserved)}")
        check_listed_once([reason.id for reason in reasons])
        return reasons

    @property
    def all_rejection_reasons(self) -> list[RejectionReason]:
        return [*self.rejection_reasons, *BUILT_IN_REASONS]
