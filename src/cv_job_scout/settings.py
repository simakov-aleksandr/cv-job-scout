"""Run settings, the workspace's `cv-job-scout.toml`. Every setting has a default, so the file may be empty."""

import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from cv_job_scout.validation import check_listed_once


def time_of_day(value: str) -> str:
    if not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("must be HH:MM, from 00:00 to 23:59")
    return value


def listed_once(values: list[str]) -> list[str]:
    check_listed_once(values)
    return values


class ModelSettings(BaseModel):
    """Aliases or full ids that `claude --model` accepts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    posts: str = Field(default="haiku", min_length=1)
    triage: str = Field(default="haiku", min_length=1)
    score: str = Field(default="sonnet", min_length=1)


class DigestSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Lowest score that gets into the digest.
    threshold: int = Field(default=70, ge=0, le=100)
    max_items: int = Field(default=10, gt=0)


class AlertSettings(BaseModel):
    """When a run is unlike the ones before it enough to say so in the digest."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # Earlier runs a run is compared with.
    window: int = Field(default=5, gt=0)
    # Change of the share that passes triage against the window's average: 0.25 is 25 points.
    pass_rate_change: float = Field(default=0.25, gt=0, le=1)
    # Runs that triaged fewer vacancies are left out of the share.
    min_triaged: int = Field(default=10, gt=0)
    # Runs in a row with nothing in the digest.
    empty_digest_runs: int = Field(default=3, gt=0)
    # How many times the window's average tokens a run spends.
    token_jump: float = Field(default=2.0, gt=1, allow_inf_nan=False)


class ScheduleSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Local times of day that `schedule install` starts a run at, as HH:MM.
    times: Annotated[
        list[Annotated[str, AfterValidator(time_of_day)]],
        Field(min_length=1),
        AfterValidator(listed_once),
    ] = ["09:00", "18:00"]


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Vacancies that go to triage in one run. The rest wait for the next one.
    max_candidates: int = Field(default=80, gt=0)
    # Vacancies, or Telegram posts, per model call.
    batch_size: int = Field(default=10, gt=0)
    # Model calls at a time.
    concurrency: int = Field(default=4, gt=0)
    # Seconds one model call has to answer.
    model_timeout: float = Field(default=600, gt=0, allow_inf_nan=False)
    # Seconds to read one source, with all the requests it takes. Some boards need a request per vacancy.
    source_timeout: float = Field(default=600, gt=0, allow_inf_nan=False)
    # Runs in a row in which a source failed or listed nothing, after which the digest calls it broken.
    broken_after: int = Field(default=2, gt=0)
    models: ModelSettings = ModelSettings()
    digest: DigestSettings = DigestSettings()
    alerts: AlertSettings = AlertSettings()
    schedule: ScheduleSettings = ScheduleSettings()
