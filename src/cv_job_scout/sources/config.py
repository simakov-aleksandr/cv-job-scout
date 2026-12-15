"""Sources the candidate picked, the workspace's `sources.toml`."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from cv_job_scout.validation import check_listed_once

BoardAdapter = Literal[
    "ashby",
    "greenhouse",
    "lever",
    "workable",
    "recruitee",
    "teamtailor",
    "personio",
    "rippling",
    "freshteam",
    "bamboohr",
    "breezy",
    "gem",
]


class Board(BaseModel):
    """One employer's board on an ATS, polled through what the ATS publishes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    adapter: BoardAdapter
    slug: str = Field(min_length=1)
    company: str = Field(min_length=1)
    # The board is on Lever's EU instance.
    eu: bool = False
    # daily: only the first run of the local day polls the board.
    frequency: Literal["every_run", "daily"] = "every_run"
    enabled: bool = True

    @property
    def name(self) -> str:
        return f"{self.adapter}:{self.slug}"

    @model_validator(mode="after")
    def only_lever_has_an_eu_instance(self) -> Self:
        if self.eu and self.adapter != "lever":
            raise ValueError("eu is only for lever boards")
        return self


class Sources(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Named after its TOML table: [[board]].
    board: list[Board] = []

    @field_validator("board")
    @classmethod
    def each_board_is_listed_once(cls, boards: list[Board]) -> list[Board]:
        check_listed_once([board.name for board in boards])
        return boards
