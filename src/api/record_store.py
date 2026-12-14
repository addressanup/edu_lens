"""SQLite transactions for the local learner record, including its released schema upgrade."""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from pydantic import ValidationError

from src.api.record_ids import LEGACY_PREFIX, legacy_id, legacy_stamp


class RecordConflict(ValueError):
    """A timestamp is ambiguous or a client has reused a permanent ID."""

    def __init__(self, message, lesson_id=None, distinct_entry=None):
        super().__init__(message)
        self.lesson_id = lesson_id
        self.distinct_entry = distinct_entry


class UpgradeRequired(Exception):
    """This client cannot reconcile an older deletion without risking an offline lesson."""


def validate_layout(db, version):
    """Check the supported record tables before migration or offline comparison."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view') LIMIT 1").fetchone():
        raise sqlite3.DatabaseError("Unrecognized learner record objects")
    tables = {row[0] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*'")}
    if version == 0 and not tables:
        return set()
    keys = {"practice": ("owner", "started"), "sync_history": ("owner", "version"), "preferences": ("owner",)}
    columns = {"practice": {"owner", "started", "entry", "flagged"},
               "sync_history": {"owner", "version", "token"}, "preferences": {"owner", "revision", "data"}}
    if version == 2:
        keys.update(practice=("owner", "lesson_id"), profile_changes=("owner", "mutation_id"))
        columns["practice"].update({"lesson_id", "changed"})
        columns["preferences"].add("version_token")
        columns["profile_changes"] = {"owner", "mutation_id", "fingerprint"}
        if tables != keys.keys():
            raise sqlite3.DatabaseError("Incomplete or unfamiliar current schema")
    elif version != 0 or "practice" not in tables or tables - keys.keys():
        raise sqlite3.DatabaseError("Unrecognized learner record database")
    for name in tables:
        fields = db.execute(f"PRAGMA table_xinfo({name})").fetchall()
        primary = tuple(row[1] for row in sorted(fields, key=lambda row: row[5]) if row[5])
        actual = {field[1] for field in fields}
        if name == "practice" and "changed" in actual:
            columns[name].add("changed")
        if primary != keys[name] or actual != columns[name] or any(field[6] for field in fields):
            raise sqlite3.DatabaseError("Unrecognized learner record layout")
    return columns["practice"]


def _initialize(db):
    # Check on opening the connection so an older database restored at the same path is upgraded.
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 2:
        return
    db.execute("BEGIN IMMEDIATE")
    with db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 2:
            return
        if version != 0:
            raise sqlite3.DatabaseError("Unsupported learner record schema")
        previous = validate_layout(db, version)
        if previous:
            db.execute("ALTER TABLE practice RENAME TO practice_legacy")
        # A deletion can arrive before a report is uploaded. In that case only its ID is known.
        db.execute("""CREATE TABLE practice (
            owner TEXT NOT NULL, lesson_id TEXT NOT NULL, started INTEGER, entry TEXT,
            flagged INTEGER NOT NULL DEFAULT 0, changed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(owner, lesson_id))""")
        if previous:
            changed = "changed" if "changed" in previous else "0"
            db.execute(f"""INSERT INTO practice(owner, lesson_id, started, entry, flagged, changed)
                         SELECT owner, 'legacy-' || started, started, entry, flagged, {changed}
                         FROM practice_legacy""")
            db.execute("DROP TABLE practice_legacy")
        db.execute("CREATE INDEX practice_changes ON practice(owner, changed)")
        db.execute("CREATE INDEX practice_stamps ON practice(owner, started)")
        db.execute("""CREATE TABLE IF NOT EXISTS sync_history (
            owner TEXT NOT NULL, version INTEGER NOT NULL, token TEXT NOT NULL,
            PRIMARY KEY (owner, version))""")
        db.execute("""CREATE TABLE IF NOT EXISTS preferences (
            owner TEXT PRIMARY KEY, revision INTEGER NOT NULL, data TEXT NOT NULL)""")
        db.execute("ALTER TABLE preferences ADD COLUMN version_token TEXT")
        db.execute("UPDATE preferences SET version_token=lower(hex(randomblob(16)))")
        db.execute("""CREATE TABLE profile_changes (
            owner TEXT NOT NULL, mutation_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
            PRIMARY KEY(owner, mutation_id))""")
        db.execute("PRAGMA user_version=2")


@contextmanager
def connection(path: Path):
    os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
    with closing(sqlite3.connect(path, timeout=5)) as db:
        _initialize(db)
        yield db


def update_profile(db, owner, change):
    saved = db.execute("SELECT data, version_token FROM preferences WHERE owner=?", (owner,)).fetchone()
    profile = json.loads(saved[0]) | {"versionToken": saved[1]} if saved else None
    if change is None:
        return profile, False
    data = change.model_dump(exclude={"versionToken", "mutationId"})
    # A legacy phone has no mutation ID. Its exact retry can still be recognized by its contents.
    fingerprint = hashlib.sha256(json.dumps(
        data | {"versionToken": change.versionToken}, sort_keys=True, separators=(",", ":")
    ).encode()).hexdigest()
    mutation_id = change.mutationId or f"legacy-{fingerprint}"
    receipt = db.execute("SELECT fingerprint FROM profile_changes WHERE owner=? AND mutation_id=?",
                         (owner, mutation_id)).fetchone()
    if receipt:
        # Return the authoritative current settings even when a later edit followed this one.
        return profile, receipt[0] == fingerprint
    revision = profile["revision"] if profile else 0
    expected = profile["versionToken"] if profile else None
    if change.revision != revision or change.versionToken != expected:
        return profile, False
    data["revision"] = revision + 1
    token = secrets.token_hex(16)
    db.execute("""INSERT OR REPLACE INTO preferences(owner, revision, data, version_token)
                  VALUES(?, ?, ?, ?)""", (owner, revision + 1, json.dumps(data), token))
    db.execute("INSERT INTO profile_changes(owner, mutation_id, fingerprint) VALUES(?, ?, ?)",
               (owner, mutation_id, fingerprint))
    return data | {"versionToken": token}, True


def current_version(db, owner):
    return db.execute("SELECT COALESCE(MAX(changed), 0) FROM practice WHERE owner=?", (owner,)).fetchone()[0]


def known_cursor(db, owner, since, token):
    return since is not None and token is not None and db.execute(
        "SELECT 1 FROM sync_history WHERE owner=? AND version=? AND token=?",
        (owner, since, token)).fetchone() is not None


def version_token(db, owner, cursor):
    row = db.execute("SELECT token FROM sync_history WHERE owner=? AND version=?", (owner, cursor)).fetchone()
    if row:
        return row[0]
    token = secrets.token_hex(16)
    db.execute("INSERT INTO sync_history VALUES (?, ?, ?)", (owner, cursor, token))
    db.execute("DELETE FROM sync_history WHERE owner=? AND version<=?", (owner, cursor - 256))
    return token


def check_legacy_history(db, owner):
    if db.execute("""SELECT 1 FROM practice WHERE owner=? AND started IS NOT NULL
                     GROUP BY started HAVING COUNT(*)>1 LIMIT 1""", (owner,)).fetchone():
        raise RecordConflict("This learner has lessons with the same start time. Update the companion to sync safely.")


def _legacy_target(db, owner, stamp, claimed_id):
    # A timestamp-only operation can identify an original timestamp-keyed row. A UUID
    # needs a matching entry in this request, even when only one row has that time.
    expected = claimed_id or legacy_id(stamp)
    row = db.execute("SELECT lesson_id FROM practice WHERE owner=? AND started=?", (owner, stamp)).fetchone()
    if row and row[0] != expected:
        raise RecordConflict("The start time cannot identify this lesson. Update the companion and review it.")
    return expected


def _legacy_entry(data):
    return {k: v for k, v in data.items() if k not in {"lessonId", "displayed", "heard"}}


def _save_entry(db, owner, entry, modern, version):
    stamp = entry.started
    lesson_id = entry.lessonId
    if not modern:
        lesson_id = _legacy_target(db, owner, stamp, lesson_id)
    data = entry.model_dump(exclude_none=True, exclude={"lessonId"})
    row = db.execute("SELECT started, entry FROM practice WHERE owner=? AND lesson_id=?",
                     (owner, lesson_id)).fetchone()
    if row is None:
        db.execute("INSERT INTO practice(owner, lesson_id, started, entry, changed) VALUES (?, ?, ?, ?, ?)",
                   (owner, lesson_id, stamp, json.dumps(data), version))
    elif row[1] is None:
        # Deletion wins over an offline retry. Remember the timestamp on its first late upload.
        if row[0] is None:
            db.execute("UPDATE practice SET started=?, changed=? WHERE owner=? AND lesson_id=?",
                       (stamp, version, owner, lesson_id))
        elif row[0] != stamp:
            raise RecordConflict("This deleted lesson has a different start time.", lesson_id)
    else:
        existing = json.loads(row[1])
        if existing != data:
            # Early releases stored null fields and omitted the source of a glasses lesson.
            # Compare the two values under the same schema without rewriting the stored report.
            try:
                existing = type(entry).model_validate(existing).model_dump(exclude_none=True, exclude={"lessonId"})
            except ValidationError as error:
                raise RecordConflict("This stored lesson cannot be reconciled with the upload.", lesson_id) from error
        if not modern:
            existing = _legacy_entry(existing)
            data = _legacy_entry(data)
        if existing != data:
            canonical = json.dumps([lesson_id, data], sort_keys=True, separators=(",", ":")).encode()
            raise RecordConflict("Another report has the same lesson identity with different content. Pending work was retained.",
                                 lesson_id, distinct_entry=canonical)
    return lesson_id


def removal_receipt(key, lesson_id, entry, cursor, snapshot_token):
    # A live receipt binds the observed report to this learner and a known snapshot branch.
    # Nothing about a deleted report is retained. Old/pruned snapshots require fresh confirmation.
    content = {key: value for key, value in entry.items() if key != "lessonId"}
    body = json.dumps([lesson_id, content, snapshot_token], sort_keys=True, separators=(",", ":")).encode()
    digest = hmac.digest(key.encode(), b"edulens/legacy-remove/v1\0" + body, "sha256").hex()
    return f"{cursor:016x}{digest}"


def _confirmed_removal(db, owner, key, lesson_id, receipt):
    row = db.execute("SELECT entry FROM practice WHERE owner=? AND lesson_id=?", (owner, lesson_id)).fetchone()
    if row is None:
        return False  # Never create a timestamp-only tombstone for an unobserved lesson.
    if row[0] is None:
        return True   # An already confirmed deletion can be safely retried.
    if not receipt:
        return False
    cursor = int(receipt[:16], 16)
    if cursor >= 2**63:
        return False
    snapshot = db.execute("SELECT token FROM sync_history WHERE owner=? AND version=?", (owner, cursor)).fetchone()
    if snapshot is None:
        return False
    expected = removal_receipt(key, lesson_id, json.loads(row[0]), cursor, snapshot[0])
    return hmac.compare_digest(receipt, expected)


def apply_reports(db, owner, changes, record_format, version, key):
    modern = record_format >= 2
    unconfirmed = []
    touched = {_save_entry(db, owner, e, modern, version) for e in changes.entries}
    # Version 1 sends the raw restored entry with a flag, but only a timestamp for a deletion.
    claimed = {e.started: e.lessonId for e in changes.entries} if not modern else {}
    for reference in changes.flagged:
        lesson_id = reference if modern else _legacy_target(db, owner, reference, claimed.get(reference))
        db.execute("""UPDATE practice SET flagged=1, changed=? WHERE owner=? AND lesson_id=?
                      AND entry IS NOT NULL AND flagged=0""", (version, owner, lesson_id))
        touched.add(lesson_id)
    for reference in changes.removed:
        lesson_id = reference if modern else _legacy_target(db, owner, reference, claimed.get(reference))
        stamp = legacy_stamp(lesson_id)
        if stamp is not None and not _confirmed_removal(
            db, owner, key, lesson_id, changes.legacyDeleteTokens.get(lesson_id)
        ):
            if record_format < 4:
                raise UpgradeRequired
            unconfirmed.append(lesson_id)
            touched.add(lesson_id)
            continue
        db.execute("""INSERT INTO practice(owner, lesson_id, started, changed) VALUES (?,?,?,?)
                      ON CONFLICT(owner, lesson_id) DO UPDATE SET entry=NULL, flagged=0, changed=excluded.changed
                      WHERE practice.entry IS NOT NULL""", (owner, lesson_id, stamp, version))
        touched.add(lesson_id)
    return touched, unconfirmed


def read_changes(db, owner, since, touched, modern):
    select = "SELECT lesson_id, started, entry, flagged FROM practice WHERE owner=?"
    sql, args = select, [owner]
    if since is not None:
        sql += " AND changed>?"
        args.append(since)
        if touched:
            placeholders = ",".join("?" for _ in touched)
            sql += f" UNION {select} AND lesson_id IN ({placeholders})"
            args.extend([owner, *touched])
    rows = db.execute(sql + " ORDER BY started DESC, lesson_id", args)
    entries, removed, flagged = [], [], []
    for lesson_id, stamp, raw, flag in rows:
        reference = lesson_id if modern else stamp
        if raw is None:
            if reference is not None:
                removed.append(reference)
            continue
        data = json.loads(raw)
        # UUID metadata survives a v1 restore because released clients store the raw JSON.
        # Migrated legacy rows retain the exact old representation on the legacy wire.
        entries.append(data | {"lessonId": lesson_id} if modern or not lesson_id.startswith(LEGACY_PREFIX) else data)
        if flag:
            flagged.append(reference)
    return {"entries": entries, "removed": removed, "flagged": flagged}
