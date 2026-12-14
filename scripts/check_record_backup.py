"""Rehearse migration of a frozen SQLite backup or compare two reconciled snapshots offline."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import TypeAdapter

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.api import record_store
from src.api.record_ids import UUID_PATTERN
from src.api.record_models import LearnerPreferences, LessonId, PracticeEntry

LESSON_ID = TypeAdapter(LessonId)


class BackupError(Exception):
    """Only fixed, non-identifying descriptions may be reported to the operator."""


class BackupMismatch(BackupError):
    """Two valid snapshots contain different records."""


def _require(ok, message):
    if not ok:
        raise BackupError(message)


def _file_state(path):
    _require(path.is_file(), "Supply an existing, standalone SQLite backup.")
    _require(not any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")),
             "Use a standalone SQLite backup without active journal or WAL files.")
    stat = path.stat()
    _require(stat.st_size > 0, "Empty backup.")
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@contextmanager
def _frozen(path, expected_sha256=None, *, role="Source"):
    # immutable avoids even SQLite's shared-memory sidecar writes. Only use on an offline copy.
    requested_path = path
    path = requested_path.resolve(strict=True)
    before = _file_state(path)
    if expected_sha256 is not None:
        _require(isinstance(expected_sha256, str) and re.fullmatch("[0-9A-Fa-f]{64}", expected_sha256),
                 f"Supply a 64-digit SHA-256 fingerprint for the {role.lower()} backup.")
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        _require(digest == expected_sha256.lower(), f"{role} backup SHA-256 differs from the expected snapshot.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        yield db
    _require(requested_path.resolve(strict=True) == path and _file_state(path) == before,
             "The backup changed during verification. Pause writes and take a new copy.")


def _unique_fields(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), "Duplicate field in stored JSON.")
    return result


def _stored_model(raw, model):
    # The server persists JSON text. Preserve it verbatim for comparison after validating every nested object.
    _require(isinstance(raw, str), "Expected a stored JSON text record.")
    try:
        return model.model_validate(json.loads(raw, object_pairs_hook=_unique_fields), strict=True)
    except (ValueError, RecursionError):
        raise BackupError("Invalid stored JSON record.") from None


def _digest(rows, owners):
    # Keep report bodies, IDs, tokens and row fingerprints out of the result.
    digest = hashlib.sha256()
    for row in rows:
        _require(isinstance(row[0], str) and re.fullmatch("[0-9a-f]{64}", row[0]), "Invalid learner identity.")
        owners.add(row[0])
        digest.update(json.dumps(row, allow_nan=False, separators=(",", ":")).encode() + b"\n")
    return digest.digest()


def _reports(db, version, columns, counts):
    identity = "lesson_id" if version else "'legacy-' || started"
    revision = "changed" if "changed" in columns else "0"
    # Independent projection of the legacy ID, including deletion markers.
    rows = db.execute(f"SELECT owner, {identity}, started, entry, flagged, {revision} FROM practice ORDER BY 1, 2")
    for owner, lesson_id, stamp, entry, flag, change in rows:
        try:
            LESSON_ID.validate_python(lesson_id, strict=True)
        except ValueError:
            raise BackupError("Invalid stored lesson identity.") from None
        _require(type(flag) is int and flag in (0, 1) and type(change) is int and change >= 0,
                 "Invalid report flag or revision.")
        _require(stamp is None or (type(stamp) is int and 0 < stamp < 2**53), "Invalid report timestamp.")
        if lesson_id.startswith("legacy-"):
            _require(lesson_id == f"legacy-{stamp}", "A legacy timestamp changed.")
        if entry is None:
            _require(not flag, "A deletion still carries a flag.")
            counts["deletions"] += 1
        else:
            report = _stored_model(entry, PracticeEntry)
            _require(report.started == stamp and report.lessonId in (None, lesson_id), "Report identity mismatch.")
            counts["reports"] += 1
            counts["flagged"] += flag
        yield owner, lesson_id, stamp, entry, flag, change


def _checked_versions(rows, name, counts):
    length = 64 if name == "receipts" else 32
    for row in rows:
        _require(isinstance(row[-1], str) and re.fullmatch(f"[0-9a-f]{{{length}}}", row[-1]),
                 "Invalid version token or receipt.")
        if name == "receipts":
            _require(isinstance(row[1], str) and (re.fullmatch(UUID_PATTERN, row[1]) or row[1] == f"legacy-{row[2]}"),
                     "Invalid preference mutation ID.")
        if name in counts:
            counts[name] += 1
        yield row


def _snapshot(db):
    _require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "SQLite integrity check failed.")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    _require(version in (0, 2), "Unsupported record schema.")
    columns = record_store.validate_layout(db, version)
    _require(columns, "Missing learner history.")
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "sync_history" in tables:
        invalid = db.execute("""
            SELECT 1 FROM sync_history AS s LEFT JOIN
                (SELECT owner, max(changed) AS latest FROM practice GROUP BY owner) AS p USING(owner)
            WHERE typeof(s.version) != 'integer' OR s.version < 0 OR s.version > coalesce(p.latest, 0)
            LIMIT 1
        """).fetchone() if "changed" in columns else db.execute(
            "SELECT 1 FROM sync_history WHERE typeof(version) != 'integer' OR version != 0 LIMIT 1").fetchone()
        _require(not invalid, "A sync cursor is outside the stored history.")
    if "profile_changes" in tables:
        # A migrated learner can have fewer receipts than revisions. Each accepted write
        # in the current format increments the revision and adds exactly one receipt.
        _require(not db.execute("""
            SELECT 1 FROM profile_changes LEFT JOIN preferences USING(owner)
            GROUP BY profile_changes.owner
            HAVING preferences.revision IS NULL OR count(*) > preferences.revision LIMIT 1
        """).fetchone(), "Preference receipts exceed the available profile revisions.")
    counts = {"reports": 0, "flagged": 0, "deletions": 0, "preferences": 0, "receipts": 0, "cursors": 0}
    owners = set()
    result = {"reports": _digest(_reports(db, version, columns, counts), owners)}

    def profiles():
        if "preferences" not in tables:
            return
        for owner, revision, data in db.execute("SELECT owner, revision, data FROM preferences ORDER BY owner"):
            saved = _stored_model(data, LearnerPreferences)
            _require(type(revision) is int and revision >= 1 and saved.revision == revision, "Preference revision mismatch.")
            _require(saved.versionToken is None and saved.mutationId is None, "Unexpected sync metadata in stored preferences.")
            counts["preferences"] += 1
            yield owner, revision, data

    result["preferences"] = _digest(profiles(), owners)
    for name, table, query in (
        ("cursors", "sync_history", "SELECT owner, version, token FROM sync_history ORDER BY 1, 2"),
        ("receipts", "profile_changes", "SELECT owner, mutation_id, fingerprint FROM profile_changes ORDER BY 1, 2"),
        ("preference versions", "preferences", "SELECT owner, version_token FROM preferences ORDER BY 1"),
    ):
        if name == "preference versions" and version == 0:
            continue
        rows = db.execute(query) if table in tables else ()
        result[name] = _digest(_checked_versions(rows, name, counts), owners)
    counts["learners"] = len(owners)
    return version, result, counts


def _compare(expected, actual):
    for field, digest in expected.items():
        if actual.get(field) != digest:
            raise BackupMismatch(f"Mismatch in {field}.")


def check_backup(backup, compare=None, *, expected_sha256=None, compare_sha256=None):
    started = time.monotonic()
    _require(compare is not None or compare_sha256 is None, "A comparison SHA-256 requires a second backup.")
    with _frozen(backup, expected_sha256) as source:
        version, expected, counts = _snapshot(source)
        if compare is not None:
            _require(not backup.samefile(compare), "Comparison requires two distinct backup files.")
            with _frozen(compare, compare_sha256, role="Comparison") as recovered:
                other, actual, _ = _snapshot(recovered)
                _require(version == other == 2, "Compare two current-schema files after reconciliation.")
                _compare(expected, actual)
        else:
            with TemporaryDirectory(prefix="edulens-migration-") as temp:
                scratch = Path(temp) / "rehearsal.sqlite3"
                with closing(sqlite3.connect(scratch)) as copy:
                    source.backup(copy)
                for _ in range(2):
                    with record_store.connection(scratch) as migrated:
                        current, actual, _ = _snapshot(migrated)
                    _require(current == 2, "Migration did not reach the current schema.")
                    _compare(expected, actual)
                    # Legacy rows acquire a random preference token on the first start only.
                    expected = actual
    return {"outcome": "passed", "sourceSchema": version,
            "operation": "compare" if compare is not None else "migrate twice",
            **counts, "elapsedMs": round((time.monotonic() - started) * 1000, 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="standalone offline SQLite snapshot")
    parser.add_argument("--compare", type=Path, help="compare against a second, already reconciled snapshot")
    parser.add_argument("--expected-sha256", help="expected SHA-256 of the first file, recorded when the snapshot was taken")
    parser.add_argument("--compare-sha256", help="expected SHA-256 of the second file supplied with --compare")
    args = parser.parse_args()
    try:
        result = check_backup(args.backup, args.compare, expected_sha256=args.expected_sha256,
                              compare_sha256=args.compare_sha256)
        print(json.dumps(result, indent=2))
    except BackupError as error:
        print(f"Backup check failed. {error}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError, RuntimeError):
        # Database errors and validation errors can include paths, identifiers and stored values.
        print("Backup check failed. Unreadable file, unsupported layout or invalid record.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
