"""Private learner records for the device-to-device rehearsal on the local lesson server."""

import hashlib
import hmac
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.ai.attempts import RecordedCheck, Stamp
from src.api.glasses import PRACTICE, local_native

router = APIRouter(prefix="/api/v1/learning-record", tags=["Learning record"])
Count = Annotated[int, Field(strict=True, ge=0, le=1_000_000)]


class PracticeEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    started: Stamp
    source: Literal["glasses", "phone_stand"] = "glasses"
    seconds: Count
    questions: Count
    answers: Count
    cues: Count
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


class LearnerPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    stage: Literal["Primary school", "Middle school", "High school"]
    language: Literal["English"]
    goal: Literal["Understand the example", "Practise on my own", "Review later"]
    support: Literal["Spoken and visual", "Spoken only", "Slower speech"]


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entries: list[PracticeEntry] = Field(default_factory=list, max_length=100)
    removed: list[Stamp] = Field(default_factory=list, max_length=100)
    flagged: list[Stamp] = Field(default_factory=list, max_length=100)
    profile: LearnerPreferences | None = None


@router.post("/sync")
def sync(changes: Changes, request: Request, authorization: str = Header(default=""),
         since: Annotated[int | None, Query(ge=0, lt=2**63)] = None,
         sync_token: Annotated[str | None, Query(alias="syncToken", pattern=r"^[a-f0-9]{32}$")] = None):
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
    # The deployment owner supplies a private directory. The file is readable only by its owner.
    path = Path(filename).expanduser()
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS practice (
                owner TEXT NOT NULL, started INTEGER NOT NULL, entry TEXT, flagged INTEGER NOT NULL DEFAULT 0,
                changed INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (owner, started))""")
            if "changed" not in {col[1] for col in db.execute("PRAGMA table_info(practice)")}:
                db.execute("ALTER TABLE practice ADD COLUMN changed INTEGER NOT NULL DEFAULT 0")
            db.execute("CREATE INDEX IF NOT EXISTS practice_changes ON practice(owner, changed)")
            db.execute("""CREATE TABLE IF NOT EXISTS sync_history (
                owner TEXT NOT NULL, version INTEGER NOT NULL, token TEXT NOT NULL,
                PRIMARY KEY (owner, version))""")
            db.execute("CREATE TABLE IF NOT EXISTS preferences (owner TEXT PRIMARY KEY, revision INTEGER, data TEXT)")
            version_query = "SELECT COALESCE(MAX(changed), 0) FROM practice WHERE owner=?"
            previous = db.execute(version_query, (owner,)).fetchone()[0]
            # A number alone cannot identify changes after a database restore.
            full_snapshot = since is None or sync_token is None or not db.execute(
                "SELECT 1 FROM sync_history WHERE owner=? AND version=? AND token=?",
                (owner, since, sync_token)).fetchone()
            version = previous + 1
            saved_profile = db.execute("SELECT revision, data FROM preferences WHERE owner=?", (owner,)).fetchone()
            revision, profile = (saved_profile[0], json.loads(saved_profile[1])) if saved_profile else (0, None)
            accepted = False
            if changes.profile and changes.profile.revision == revision:
                revision += 1
                profile = changes.profile.model_dump() | {"revision": revision}
                db.execute("INSERT OR REPLACE INTO preferences VALUES(?,?,?)", (owner, revision, json.dumps(profile)))
                accepted = True
            for entry in changes.entries:
                db.execute("INSERT OR IGNORE INTO practice(owner, started, entry, changed) VALUES (?,?,?,?)",
                           (owner, entry.started, entry.model_dump_json(exclude_none=True), version))
            for stamp in changes.flagged:
                db.execute("UPDATE practice SET flagged=1, changed=? WHERE owner=? AND started=? AND entry IS NOT NULL AND flagged=0",
                           (version, owner, stamp))
            for stamp in changes.removed:
                # Keep only a deletion marker so an offline device cannot re-upload an erased report.
                db.execute("""INSERT INTO practice(owner, started, changed) VALUES (?,?,?)
                           ON CONFLICT(owner, started) DO UPDATE SET entry=NULL, flagged=0, changed=excluded.changed
                           WHERE practice.entry IS NOT NULL""", (owner, stamp, version))
            cursor = db.execute(version_query, (owner,)).fetchone()[0]
            db.execute("INSERT OR IGNORE INTO sync_history VALUES (?, ?, lower(hex(randomblob(16))))", (owner, cursor))
            if cursor != previous:
                # Older devices can always rejoin by fetching a full snapshot.
                db.execute("DELETE FROM sync_history WHERE owner=? AND version<=?", (owner, cursor - 256))
            token = db.execute("SELECT token FROM sync_history WHERE owner=? AND version=?", (owner, cursor)).fetchone()[0]
            select = "SELECT started, entry, flagged FROM practice WHERE owner=?"
            query, params = select, [owner]
            if not full_snapshot:
                query += " AND changed>?"
                params.append(since)
                # A retried or stale upload must still receive the authoritative row, including a deletion.
                touched = {e.started for e in changes.entries} | set(changes.flagged) | set(changes.removed)
                if touched:
                    placeholders = ",".join("?" for _ in touched)
                    query += f" UNION {select} AND started IN ({placeholders})"
                    params.extend([owner, *touched])
            rows = db.execute(query + " ORDER BY started DESC", params).fetchall()
    except (OSError, sqlite3.Error) as error:
        raise HTTPException(503, "The learner record could not be saved. Try again.") from error
    return {"profile": profile, "profileAccepted": accepted, "cursor": cursor, "syncToken": token,
            "fullSnapshot": full_snapshot,
            "entries": [json.loads(entry) for _, entry, _ in rows if entry is not None],
            "removed": [stamp for stamp, entry, _ in rows if entry is None],
            "flagged": [stamp for stamp, entry, flag in rows if entry is not None and flag]}
