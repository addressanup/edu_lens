"""Persisted learner record fields shared by sync and the offline backup checker."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from src.ai.attempts import RecordedCheck, Stamp
from src.ai.catalog import PRACTICE
from src.api.record_ids import LEGACY_PREFIX, UUID_PATTERN, legacy_stamp

Count = Annotated[int, Field(strict=True, ge=0, le=1_000_000)]
LessonId = Annotated[str, Field(pattern=rf"^(?:{UUID_PATTERN}|{LEGACY_PREFIX}[1-9][0-9]{{0,15}})$")]
MutationId = Annotated[str, Field(pattern=rf"^{UUID_PATTERN}$")]
ProfileToken = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class PracticeEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lessonId: LessonId | None = None
    started: Stamp
    source: Literal["glasses", "phone_stand"] = "glasses"
    seconds: Count
    questions: Count
    answers: Count
    cues: Count
    displayed: Count | None = None
    heard: Count | None = None
    practice: str | None = None
    guided: bool = False
    check: RecordedCheck | None = None
    attempts: list[RecordedCheck] | None = Field(default=None, max_length=100)

    @field_validator("practice")
    @classmethod
    def known_topic(cls, value):
        if value is not None and value not in PRACTICE:
            raise ValueError("Unknown practice topic")
        return value

    @model_validator(mode="after")
    def check_legacy_id(self):
        if self.lessonId and legacy_stamp(self.lessonId) not in (None, self.started):
            raise ValueError("A migrated lesson ID must match its original start time")
        return self


class LearnerPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    versionToken: ProfileToken | None = None
    mutationId: MutationId | None = None
    stage: Literal["Primary school", "Middle school", "High school"]
    language: Literal["English"]
    goal: Literal["Understand the example", "Practise on my own", "Review later"]
    support: Literal["Spoken and visual", "Spoken only", "Slower speech"]
