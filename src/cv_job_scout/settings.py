"""Run settings, the workspace's `cv-job-scout.toml`. Every setting has a default, so the file may be empty."""

from pydantic import BaseModel, ConfigDict, Field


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


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Vacancies, or Telegram posts, per model call.
    batch_size: int = Field(default=10, gt=0)
    # Seconds to read one source, with all the requests it takes. Some boards need a request per vacancy.
    source_timeout: float = Field(default=600, gt=0, allow_inf_nan=False)
    models: ModelSettings = ModelSettings()
    digest: DigestSettings = DigestSettings()
