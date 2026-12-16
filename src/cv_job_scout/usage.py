"""Tokens the models spend, as Claude Code reports them."""

from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict, Field


class ModelUsage(BaseModel):
    """What one model spent, in one call or in a whole run."""

    model_config = ConfigDict(frozen=True)

    model: str
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cache_read_tokens: int = Field(ge=0)
    cache_creation_tokens: int = Field(ge=0)

    @property
    def total(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_creation_tokens
        )

    def __add__(self, other: ModelUsage) -> ModelUsage:
        """Of the same model."""
        return ModelUsage(
            model=self.model,
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_creation_tokens=self.cache_creation_tokens
            + other.cache_creation_tokens,
        )


def sum_by_model(usages: Iterable[ModelUsage]) -> list[ModelUsage]:
    """One entry per model, by its name."""
    sums: dict[str, ModelUsage] = {}
    for usage in usages:
        known = sums.get(usage.model)
        sums[usage.model] = known + usage if known else usage
    return [sums[model] for model in sorted(sums)]
