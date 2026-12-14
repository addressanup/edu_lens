"""Bounded, text-free evidence shared by the lesson handshake and record sync."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from src.ai.catalog import CHECKS

Stamp = Annotated[int, Field(strict=True, gt=0, lt=2**53)]
Reason = Literal["valid", "misconception", "guessed_or_unclear"]
Gap = Literal["additive_scaling", "scale_factor", "inverse_operation"]


class Attempt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    item: int = Field(ge=0, lt=len(CHECKS))
    result: Literal["asked", "matched", "revisit"]
    reasoningStatus: Reason | None = None
    gap: Gap | None = None


class PriorAttempt(Attempt):
    started: Stamp


class RecordedCheck(Attempt):
    # Older records only tracked whether someone spoke. It is never evidence of understanding.
    responded: bool | None = None
    elapsedDays: int | None = Field(default=None, ge=0, le=100000)
    # Snapshot of the comparison made when the question was offered. Never infer it from elapsed time.
    comparison: Literal["similar", "different"] | None = None
