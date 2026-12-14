"""Private learner record synchronization for the paired Android companion."""

import hashlib
import hmac
import logging
import os
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from src.ai.attempts import Stamp
from src.api import record_store
from src.api.access import local_native
from src.api.record_ids import LEGACY_PREFIX, legacy_stamp
from src.api.record_models import LearnerPreferences, LessonId, PracticeEntry


@asynccontextmanager
async def initialize_records(_app):
    filename = os.environ.get("EDULENS_RECORD_DB")
    if filename and os.environ.get("EDULENS_RECORD_KEY_HASHES"):
        try:
            with record_store.connection(Path(filename).expanduser()):
                pass
        except (OSError, sqlite3.Error):
            # The local tutor is still useful when the optional record store is offline.
            logging.getLogger(__name__).warning("Learner records unavailable at startup.")
    yield


router = APIRouter(prefix="/api/v1/learning-record", tags=["Learning record"], lifespan=initialize_records)


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entries: list[PracticeEntry] = Field(default_factory=list, max_length=100)
    removed: list[Stamp | LessonId] = Field(default_factory=list, max_length=100)
    flagged: list[Stamp | LessonId] = Field(default_factory=list, max_length=100)
    legacyDeleteTokens: dict[LessonId, Annotated[str, Field(pattern="^[0-9a-f]{80}$")]] = Field(default_factory=dict, max_length=100)
    profile: LearnerPreferences | None = None

    def validate_format(self, modern):
        for entry in self.entries:
            if modern and entry.lessonId is None:
                raise HTTPException(422, "Include each lesson ID when syncing record format 2.")
        for ref in (*self.flagged, *self.removed):
            if modern != isinstance(ref, str):
                raise HTTPException(422, "Use lesson IDs in record format 2 and timestamps in format 1.")
            if modern and (stamp := legacy_stamp(ref)) is not None and stamp >= 2**53:
                raise HTTPException(422, "Invalid migrated lesson timestamp.")


@router.post("/sync")
def sync(changes: Changes, request: Request, authorization: str = Header(default=""),
         since: Annotated[int | None, Query(ge=0, lt=2**63)] = None,
         sync_token: Annotated[str | None, Query(alias="syncToken", pattern=r"^[a-f0-9]{32}$")] = None,
         record_format: Annotated[int, Query(alias="format", ge=1, le=4)] = 1):
    if not local_native(request):
        raise HTTPException(403, "Use the paired development connection.")
    filename = os.environ.get("EDULENS_RECORD_DB")
    allowed = os.environ.get("EDULENS_RECORD_KEY_HASHES", "").split(",")
    if not filename or not any(allowed):
        raise HTTPException(503, "Learner records are not configured on this server.")
    scheme, _, key = authorization.partition(" ")
    owner = hashlib.sha256(key.encode()).hexdigest()
    if scheme != "Bearer" or not 40 <= len(key) <= 128 or not any(hmac.compare_digest(owner, k.strip()) for k in allowed):
        raise HTTPException(401, "The learner key was not recognized.")
    modern = record_format >= 2
    changes.validate_format(modern)
    if changes.legacyDeleteTokens and (record_format < 4 or any(
        not ref.startswith(LEGACY_PREFIX) or ref not in changes.removed for ref in changes.legacyDeleteTokens
    )):
        raise HTTPException(422, "Include a legacy deletion receipt only for its format-4 removal.")
    try:
        with record_store.connection(Path(filename).expanduser()) as db:
            writes = changes.entries or changes.removed or changes.flagged or changes.profile
            # A pure delta or restore can share a read transaction. A new learner needs one token.
            write = writes or not db.execute("SELECT 1 FROM sync_history WHERE owner=? LIMIT 1", (owner,)).fetchone()
            reserve_start = time.monotonic_ns()
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            reserve_end = time.monotonic_ns()
            if not modern:
                record_store.check_legacy_history(db, owner)
            full = not record_store.known_cursor(db, owner, since, sync_token)
            previous = record_store.current_version(db, owner)
            profile, accepted = record_store.update_profile(db, owner, changes.profile)
            touched, unconfirmed = record_store.apply_reports(db, owner, changes, record_format, previous + 1, key)
            cursor = record_store.current_version(db, owner) if touched else previous
            token = record_store.version_token(db, owner, cursor)
            reports = record_store.read_changes(db, owner, None if full else since, touched, modern)
            # Older phones apply every returned tombstone unconditionally, including to reports
            # outside this batch. A timestamp alone cannot establish those reports' identities.
            uncertain = [ref for ref in reports["removed"] if not modern or ref.startswith(LEGACY_PREFIX)]
            if uncertain and record_format < 3:
                raise record_store.UpgradeRequired
            if record_format >= 3:
                reports["reviewDeleted"] = uncertain
                reports["removed"] = [ref for ref in reports["removed"] if not ref.startswith(LEGACY_PREFIX)]
            if record_format == 4:
                reports["unconfirmedRemovals"] = unconfirmed
                reports["legacyDeleteTokens"] = {
                    entry["lessonId"]: record_store.removal_receipt(
                        key, entry["lessonId"], entry, cursor, token
                    ) for entry in reports["entries"] if entry["lessonId"].startswith(LEGACY_PREFIX)
                }
            # Closing an uncommitted connection rolls back the whole request on any error.
            start = time.perf_counter_ns()
            db.commit()
            if write:
                commit_ms = (time.perf_counter_ns() - start) / 1e6
                request.state.record_write_times = (reserve_start, reserve_end, commit_ms)
    except record_store.UpgradeRequired:
        return JSONResponse(status_code=409, content={"code": "upgrade_required", "detail":
                            "Update the companion before reconciling these older deletions. Pending work is retained."})
    except record_store.RecordConflict as error:
        if modern and error.lesson_id is not None:
            body = {"detail": str(error), "lessonId": error.lesson_id}
            if record_format >= 3:
                body["format"] = record_format
                if error.distinct_entry is not None:
                    # One replacement across devices and lost replies. No lookup table or retained fingerprint.
                    tag = hmac.digest(key.encode(), b"edulens/live-collision/v1\0" + error.distinct_entry, "sha256")
                    body["replacementId"] = str(UUID(bytes=tag[:16], version=4))
            return JSONResponse(status_code=409, content=body)
        raise HTTPException(409, str(error)) from error
    except (OSError, sqlite3.Error) as error:
        raise HTTPException(503, "The learner record could not be saved. Try again.") from error
    result = {"format": record_format, "profile": profile, "profileAccepted": accepted, "cursor": cursor,
              "syncToken": token, "fullSnapshot": full, **reports}
    if changes.profile and not accepted and changes.profile.versionToken is None and profile and not modern:
        result["profileIssue"] = "Update the companion and reload current preferences before editing."
    # The stored reports, preferences and sync metadata are already JSON values.
    # Encode them once in this worker, including for a large restore.
    return JSONResponse(result)
