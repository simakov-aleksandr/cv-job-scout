"""Candidate profile, the workspace's `profile.toml`: everything the engine knows about the candidate."""

from pydantic import BaseModel, ConfigDict, Field, field_validator

from cv_job_scout.validation import check_listed_once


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


class CandidateProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate: Candidate
    resumes: list[Resume] = Field(min_length=1)
    rejection_reasons: list[RejectionReason] = []
    hard_conditions: HardConditions = HardConditions()

    @field_validator("resumes")
    @classmethod
    def each_resume_has_its_own_name(cls, resumes: list[Resume]) -> list[Resume]:
        check_listed_once([resume.name for resume in resumes])
        return resumes

    @property
    def all_rejection_reasons(self) -> list[RejectionReason]:
        return [*self.rejection_reasons, *BUILT_IN_REASONS]
