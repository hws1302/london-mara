from typing import Annotated, Literal, Optional

from pydantic import BaseModel, BeforeValidator, Field


# Site placeholders meaning "no value": en-dash, em-dash, hyphen, blank.
_BLANK_TOKENS = frozenset({"", "–", "—", "-"})
# Race-status tokens that appear in numeric columns (place) but can't be parsed as int.
# Treat as None for OptInt; OptStr keeps them as-is (the status itself may be useful).
_NON_NUMERIC_STATUSES = frozenset({"DSQ", "DNF", "DNS", "DQ"})


def _str_to_none(v):
    if v is None:
        return None
    if isinstance(v, str) and v.strip() in _BLANK_TOKENS:
        return None
    return v


def _int_to_none(v):
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        if s in _BLANK_TOKENS or s.upper() in _NON_NUMERIC_STATUSES:
            return None
    return v


OptInt = Annotated[Optional[int], BeforeValidator(_int_to_none)]
OptStr = Annotated[Optional[str], BeforeValidator(_str_to_none)]

SplitDistance = Literal[
    "5K", "10K", "15K", "20K", "Half", "25K", "30K", "35K", "40K", "Finish"
]
SPLIT_DISTANCES: tuple[SplitDistance, ...] = (
    "5K", "10K", "15K", "20K", "Half", "25K", "30K", "35K", "40K", "Finish",
)


class Individual(BaseModel):
    idp: str
    name: str
    runner_number: str
    event: str  # observed: "Mass", "Virtual"; left open in case the full dataset has more
    category: str
    club: OptStr = None
    place_overall: OptInt = None
    place_gender: OptInt = None
    place_category: OptInt = None
    finish_time: OptStr = None


class Split(BaseModel):
    distance: SplitDistance
    time_of_day: OptStr = None
    elapsed: OptStr = None
    diff: OptStr = None
    min_per_km: OptStr = None
    kmh: OptStr = None
    place: OptInt = None


class RunnerResult(BaseModel):
    individual: Individual
    splits: list[Split] = Field(default_factory=list)


class FailedFetch(BaseModel):
    idp: str
    name: Optional[str] = None
    error_type: str
    error_message: str
    attempts: int
    timestamp: str
