"""Sources the candidate picked, the workspace's `sources.toml`."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from cv_job_scout.validation import check_listed_once

BoardAdapter = Literal["ashby"]


class Board(BaseModel):
    """One employer's board on an ATS, polled through the ATS's public API."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    adapter: BoardAdapter
    slug: str = Field(min_length=1)
    company: str = Field(min_length=1)

    @property
    def name(self) -> str:
        return f"{self.adapter}:{self.slug}"


class Sources(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Named after its TOML table: [[board]].
    board: list[Board] = []

    @field_validator("board")
    @classmethod
    def each_board_is_listed_once(cls, boards: list[Board]) -> list[Board]:
        check_listed_once([board.name for board in boards])
        return boards
