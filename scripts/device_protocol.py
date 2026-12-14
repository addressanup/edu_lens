"""Read the private, pre-agreed workload for repeated physical Android trials."""

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True)


class Protocol(StrictRecord):
    mode: Literal["phone", "glasses"]
    task: Literal["lesson", "interruption", "background", "permission", "spoken-pause", "page-pause",
                  "standby", "disconnect", "worksheet-switch", "history"]
    seconds: int = Field(ge=1, le=86400)
    repetitions: int = Field(ge=3, le=100)
    setup: str = Field(pattern=r"\S", max_length=8192)
    # Earlier P1 reports remain readable. E1 needs explicit settings for the adult worksheet.
    accessibility: Literal["standard", "large-text", "talkback", "talkback-large-text"] | None = None
    audioRoute: Literal["silent", "speaker", "headphones", "glasses"] | None = None
    connection: Literal["usb", "local-network"] | None = None
    maxPeakAppPssKiB: int | None = Field(gt=0)
    maxJankyPercent: float | None = Field(ge=0, le=100)


def read_record(path: Path, model):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("Duplicate field.")
        return data

    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16384:
        raise ValueError("Expected one small JSON file.")
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        return model.model_validate(data), hashlib.sha256(raw).hexdigest()
    except (ValueError, RecursionError):
        raise ValueError("Invalid trial file.") from None


def binding(plan: Protocol, digest: str):
    return {**plan.model_dump(include={"mode", "task", "seconds", "repetitions"}), "protocolSha256": digest}


def load_protocol(path: Path):
    """Bind the setup and budgets to each capture without copying operator notes."""
    return binding(*read_record(path, Protocol))
