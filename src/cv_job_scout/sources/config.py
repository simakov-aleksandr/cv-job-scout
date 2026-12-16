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

AggregatorAdapter = Literal["hn", "remotive", "himalayas"]

CHANNEL_NAME = r"^[A-Za-z][A-Za-z0-9_]{3,31}$"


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


class Aggregator(BaseModel):
    """A search of a site that lists many employers' vacancies. Each vacancy names its own company."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    adapter: AggregatorAdapter
    # Tells apart several searches of one aggregator.
    label: str | None = Field(default=None, min_length=1)
    # Query parameters of the search, as the aggregator's API names them.
    params: dict[str, str | int | bool] = {}
    enabled: bool = True

    @property
    def name(self) -> str:
        return f"{self.adapter}:{self.label}" if self.label else self.adapter

    @model_validator(mode="after")
    def hn_has_nothing_to_search(self) -> Self:
        if self.params and self.adapter == "hn":
            raise ValueError("hn takes no params: it reads the whole thread")
        return self


class TelegramChannel(BaseModel):
    """A public channel, read through its web preview. Its posts are turned into vacancies by a model."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # As in t.me/<channel>.
    channel: str = Field(pattern=CHANNEL_NAME)
    enabled: bool = True

    @property
    def name(self) -> str:
        # Telegram does not tell the case apart.
        return f"telegram:{self.channel.lower()}"


# The sources that list vacancies themselves. A Telegram channel gives posts.
type VacancySource = Board | Aggregator


class Sources(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Named after their TOML tables: [[board]], [[aggregator]], [[telegram]].
    board: list[Board] = []
    aggregator: list[Aggregator] = []
    telegram: list[TelegramChannel] = []

    @field_validator("board", "aggregator", "telegram")
    @classmethod
    def each_source_is_listed_once[T: (Board, Aggregator, TelegramChannel)](
        cls, sources: list[T]
    ) -> list[T]:
        check_listed_once([source.name for source in sources])
        return sources
