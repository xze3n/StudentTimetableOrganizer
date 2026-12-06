"""Structured timetable request: what the language model must produce (Milestone 2, section 2.1).

The model never builds a timetable. It turns the student's message into this
validated object, which is the only input the solver accepts.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Day = Literal["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
ActivityType = Literal["Curs", "Seminar", "Laborator"]
_TIME = re.compile(r"^([01]\d|2[0-4]):00$")


def _check_time(v: str) -> str:
    if not _TIME.match(v):
        raise ValueError("times are whole hours written as HH:00, e.g. '08:00', '24:00'")
    return v


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Context(_Strict):
    academic_year: str = Field(pattern=r"^\d{4}-\d{4}$")
    semester: Literal[1, 2]
    specialization: str
    teaching_language: str
    study_year: int = Field(ge=1, le=4)
    group: str = Field(pattern=r"^\d{3,4}$")
    subgroup: Literal["1", "2"] | None = None


# --- hard constraints -----------------------------------------------------------


class Unavailable(_Strict):
    type: Literal["unavailable"]
    day: Day
    start: str = Field(alias="from")
    end: str = Field(alias="to")

    _t = field_validator("start", "end")(classmethod(lambda cls, v: _check_time(v)))

    @model_validator(mode="after")
    def _order(self):
        if self.start >= self.end:
            raise ValueError("'from' must be before 'to'")
        return self


class FreeDay(_Strict):
    type: Literal["free_day"]
    day: Day


class RefusedAlternative(_Strict):
    type: Literal["refused_alternative"]
    course: str
    activity_type: ActivityType
    group: str
    subgroup: Literal["1", "2"] | None = None


HardConstraint = Annotated[Union[Unavailable, FreeDay, RefusedAlternative], Field(discriminator="type")]


# --- preferences ----------------------------------------------------------------


class _Pref(_Strict):
    priority: int = Field(default=1, ge=1, le=5)  # 1 = most important


class NotBefore(_Pref):
    type: Literal["not_before"]
    time: str
    day: Day | None = None  # None: every day
    _t = field_validator("time")(classmethod(lambda cls, v: _check_time(v)))


class NotAfter(_Pref):
    type: Literal["not_after"]
    time: str
    day: Day | None = None
    _t = field_validator("time")(classmethod(lambda cls, v: _check_time(v)))


class PreferFreeDay(_Pref):
    type: Literal["free_day"]
    day: Day


class FewerDays(_Pref):
    type: Literal["fewer_days"]


class ShorterGaps(_Pref):
    type: Literal["shorter_gaps"]


Preference = Annotated[
    Union[NotBefore, NotAfter, PreferFreeDay, FewerDays, ShorterGaps], Field(discriminator="type")
]


class TimetableRequest(_Strict):
    context: Context
    hard_constraints: list[HardConstraint] = []
    preferences: list[Preference] = []
    # Courses the student does not take (e.g. optional courses they did not choose).
    # The official pages do not mark optional courses, so the student says which ones they skip.
    excluded_courses: list[str] = []
