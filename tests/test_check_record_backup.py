import hashlib
import json
import shutil
import sqlite3
import sys
from contextlib import closing, contextmanager
from functools import partial

import pytest

from scripts import check_record_backup as check
from scripts import rehearse_recovery as rehearsal
from src.api import record_store


def _current(path):
    rehearsal._seed(path)
    with record_store.connection(path) as db, db:
        db.execute("INSERT INTO profile_changes VALUES (?,?,?)",
                   (rehearsal.OWNERS["primary"], "33333333-3333-4333-8333-333333333333", "a" * 64))


@pytest.mark.parametrize("schema", ["original", "timestamp", "current"])
def test_rehearses_frozen_copy_without_touching_source(tmp_path, monkeypatch, schema):
    backup = tmp_path / "fictional ?# snapshot.sqlite3"
    monkeypatch.setenv("EDULENS_RECORD_DB", str(tmp_path / "must-not-exist"))
    monkeypatch.setattr(check, "TemporaryDirectory", partial(check.TemporaryDirectory, dir=tmp_path))
    if schema == "current":
        _current(backup)
    else:
        rehearsal._seed(backup)
        if schema == "original":
            with closing(sqlite3.connect(backup)) as db, db:
                db.executescript("""
                    DROP TABLE preferences; DROP TABLE sync_history; DROP INDEX practice_changes;
                    ALTER TABLE practice RENAME TO old_practice;
                    CREATE TABLE practice(owner TEXT, started INTEGER, entry TEXT, flagged INTEGER,
                                          PRIMARY KEY(owner, started));
                    INSERT INTO practice SELECT owner,started,entry,flagged FROM old_practice;
                    DROP TABLE old_practice;
                """)
    backup.chmod(0o400)
    before = backup.read_bytes(), backup.stat().st_mtime_ns
    result = check.check_backup(backup)
    assert result.pop("elapsedMs") >= 0
    assert result == {"operation": "migrate twice", "outcome": "passed", "sourceSchema": 2 if schema == "current" else 0,
                      "learners": 2, "reports": 4, "flagged": 2, "deletions": 2, "receipts": int(schema == "current"),
                      "preferences": 0 if schema == "original" else 2, "cursors": 0 if schema == "original" else 2}
    assert (backup.read_bytes(), backup.stat().st_mtime_ns) == before
    assert list(tmp_path.iterdir()) == [backup]


@pytest.mark.parametrize("update", [
    "UPDATE practice SET flagged=0",
    "UPDATE practice SET changed=changed+1",
    "DELETE FROM practice WHERE entry IS NULL",
    "UPDATE practice SET entry=replace(entry, 'matched', 'revisit')",
    "UPDATE sync_history SET token=lower(hex(randomblob(16)))",
    "UPDATE preferences SET version_token=lower(hex(randomblob(16)))",
    "UPDATE preferences SET data=replace(data,'High school','Middle school')",
    "UPDATE profile_changes SET fingerprint=lower(hex(randomblob(32)))",
])
def test_compare_detects_recovery_drift(tmp_path, update):
    original, recovered = tmp_path / "original", tmp_path / "restored"
    _current(original)
    shutil.copyfile(original, recovered)
    assert check.check_backup(original, recovered)["operation"] == "compare"
    with closing(sqlite3.connect(recovered)) as db, db:
        db.execute(update)
    with pytest.raises(check.BackupError, match="Mismatch"):
        check.check_backup(original, recovered)


def test_first_migration_and_second_open_are_both_checked(tmp_path, monkeypatch):
    legacy = tmp_path / "source"
    rehearsal._seed(legacy)
    connection = record_store.connection
    opens = []

    @contextmanager
    def mutate(path):
        opens.append(path)
        with connection(path) as db, db:
            if len(opens) == 2:
                db.execute("UPDATE preferences SET version_token=lower(hex(randomblob(16)))")
            yield db

    monkeypatch.setattr(record_store, "connection", mutate)
    with pytest.raises(check.BackupError, match="preference versions"):
        check.check_backup(legacy)
    assert len(opens) == 2 and opens[0] == opens[1] != legacy


def test_pinned_backup_rejects_a_valid_snapshot_from_another_time(tmp_path, monkeypatch, capsys):
    path = tmp_path / "private-learner-snapshot"
    _current(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    compare = tmp_path / "logical-copy"
    shutil.copyfile(path, compare)
    argv = ["check", str(path), "--expected-sha256", digest.upper(), "--compare", str(compare)]
    monkeypatch.setattr(sys, "argv", argv)
    assert check.main() == 0
    assert json.loads(capsys.readouterr().out)["operation"] == "compare"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE practice SET flagged=0")
    assert check.check_backup(path)["outcome"] == "passed"
    after = path.read_bytes(), path.stat().st_mtime_ns
    assert check.main() == 1
    output = capsys.readouterr()
    assert not output.out and "expected snapshot" in output.err
    assert all(value not in output.err for value in (str(path), digest, digest.upper()))
    assert (path.read_bytes(), path.stat().st_mtime_ns) == after


@pytest.mark.parametrize("digest", ["", "0" * 63, "z" * 64])
def test_invalid_expected_fingerprint_is_rejected_before_migration(tmp_path, digest):
    path = tmp_path / "source"
    rehearsal._seed(path)
    with pytest.raises(check.BackupError, match="64-digit"):
        check.check_backup(path, expected_sha256=digest)


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_refuses_live_sidecars_and_self_comparison(tmp_path, suffix):
    source = tmp_path / "backup"
    _current(source)
    with pytest.raises(check.BackupError, match="distinct"):
        check.check_backup(source, source)
    (tmp_path / ("backup" + suffix)).touch()
    with pytest.raises(check.BackupError, match="standalone"):
        check.check_backup(source)


@pytest.mark.parametrize("error", ["absent", "empty", "damaged", "unrelated", "future", "body", "stamp", "profile"])
def test_cli_failure_is_private(tmp_path, error, monkeypatch, capsys):
    path = tmp_path / "private-name"
    if error == "empty":
        path.touch()
    elif error == "damaged":
        path.write_bytes(b"private-marker")
    elif error != "absent":
        rehearsal._seed(path)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute({"future": "PRAGMA user_version=99", "unrelated": "DROP TABLE practice",
                        "stamp": "UPDATE practice SET started=started+100",
                        "body": "UPDATE practice SET entry='private-marker'",
                        "profile": "UPDATE preferences SET revision=42"}[error])
    monkeypatch.setattr(sys, "argv", ["check", str(path)])
    assert check.main() == 1
    output = capsys.readouterr()
    assert not output.out and "Backup check failed" in output.err
    assert all(secret not in output.err for secret in ["private-marker", "private-name", *rehearsal.OWNERS.values()])
    assert path.exists() == (error != "absent")


@pytest.mark.parametrize("ddl", [
    "CREATE TABLE unrelated(owner TEXT PRIMARY KEY)",
    "CREATE TABLE practice(owner TEXT, started INTEGER, entry TEXT, flagged INTEGER)",
    "CREATE TABLE practice(owner TEXT, started INTEGER, entry TEXT, flagged INTEGER, notes TEXT, PRIMARY KEY(owner,started))",
    ("CREATE TABLE practice(owner TEXT, started INTEGER, entry TEXT, flagged INTEGER, PRIMARY KEY(owner,started));"
    "CREATE VIEW pending AS SELECT * FROM practice"),
    ("CREATE TABLE practice(owner TEXT, lesson_id TEXT, started INTEGER, entry TEXT, flagged INTEGER, changed INTEGER,"
    " PRIMARY KEY(owner,lesson_id)); INSERT INTO practice VALUES('fictional','12345678-1234-4123-8123-000000000090',90,NULL,0,1)"),
])
def test_opening_unknown_unversioned_layout_never_replaces_history(tmp_path, ddl):
    path = tmp_path / "fixture.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.executescript(ddl)
    original = path.read_bytes()
    with pytest.raises(sqlite3.DatabaseError, match="Unrecognized"), record_store.connection(path):
        pytest.fail("Unknown layout was opened for normal operation")
    assert original == path.read_bytes()


def test_comparison_preserves_same_time_reports_and_tombstone_without_start_time(tmp_path):
    path = tmp_path / "same-time"
    _current(path)
    with record_store.connection(path) as db, db:
        entry = rehearsal._report(10, rehearsal.NEW_LESSON, 12)
        del entry["lessonId"]
        db.execute("INSERT INTO practice VALUES(?,?,10,?,0,3)",
                   (rehearsal.OWNERS["primary"], rehearsal.NEW_LESSON, json.dumps(entry)))
        db.execute("INSERT INTO practice VALUES(?,?,NULL,NULL,0,4)",
                   (rehearsal.OWNERS["primary"], "33333333-3333-4333-8333-333333333333"))
    totals = check.check_backup(path)
    assert (totals["reports"], totals["deletions"]) == (5, 3)


@pytest.mark.parametrize("damage", [
    "ALTER TABLE practice ADD COLUMN unexpected TEXT DEFAULT 'value'",
    "ALTER TABLE practice ADD COLUMN calculated INTEGER GENERATED ALWAYS AS (started + 1) VIRTUAL",
    ("CREATE TABLE staging AS SELECT * FROM practice; DROP TABLE practice;"
     " ALTER TABLE staging RENAME TO practice"),
    "UPDATE sync_history SET version=99",
    "UPDATE profile_changes SET mutation_id='unrecognized'",
    "UPDATE profile_changes SET mutation_id='legacy-'||lower(hex(randomblob(32)))",
    "DELETE FROM preferences",
])
def test_detects_unknown_schema_and_unusable_history(tmp_path, damage):
    source, recovered = tmp_path / "original", tmp_path / "recovered"
    _current(source)
    shutil.copyfile(source, recovered)
    with closing(sqlite3.connect(recovered)) as db, db:
        db.executescript(damage)
    with pytest.raises((check.BackupError, sqlite3.DatabaseError)):
        check.check_backup(source, recovered)
    with pytest.raises((check.BackupError, sqlite3.DatabaseError)):
        check.check_backup(recovered)


def test_cli_pins_both_distinct_physical_files_even_if_logically_equal(tmp_path, monkeypatch, capsys):
    original, recovered = tmp_path / "private-original", tmp_path / "private-recovered"
    _current(original)
    # SQLite's backup API can produce different bytes with identical application rows.
    rehearsal._backup(original, recovered)
    digests = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (original, recovered)]
    assert digests[0] != digests[1]
    argv = ["check", str(original), "--expected-sha256", digests[0], "--compare", str(recovered), "--compare-sha256"]
    monkeypatch.setattr(sys, "argv", [*argv, digests[1].upper()])
    assert check.main() == 0
    ok = capsys.readouterr()
    assert json.loads(ok.out)["operation"] == "compare" and not ok.err
    for bad in (digests[0], "bad-private-pin"):
        monkeypatch.setattr(sys, "argv", [*argv, bad])
        assert check.main() == 1
        failed = capsys.readouterr()
        assert not failed.out and "comparison" in failed.err.lower()
        assert all(value not in ok.out + failed.err for value in (*digests, digests[1].upper(), bad, *map(str, (original, recovered))))
    assert digests == [hashlib.sha256(path.read_bytes()).hexdigest() for path in (original, recovered)]
    assert set(tmp_path.iterdir()) == {original, recovered}


def test_comparison_pin_requires_a_comparison_before_opening_any_source(tmp_path):
    with pytest.raises(check.BackupError, match="second backup"):
        check.check_backup(tmp_path / "missing", compare_sha256="a" * 64)


@pytest.mark.parametrize("table,column", [("practice", "lesson_id"), ("practice", "owner"), ("preferences", "owner")])
def test_unreadable_identities_give_private_diagnostics_to_callers(tmp_path, table, column):
    path = tmp_path / "private-rehearsal"
    _current(path)
    marker = "private-learner-label"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"UPDATE {table} SET {column}=? WHERE rowid=(SELECT min(rowid) FROM {table})", (marker,))
    with pytest.raises(check.BackupError) as error:
        check.check_backup(path)
    assert marker not in str(error.value) and str(path) not in str(error.value)


@pytest.mark.parametrize(("table", "field", "old", "new"), [
    ("practice", "entry", '"questions": 2', '"questions": 99, "questions": 2'),
    ("practice", "entry", '"result": "matched"', '"result": "revisit", "result": "matched"'),
    ("preferences", "data", '"goal": "Review later"', '"goal": "Understand the example", "goal": "Review later"'),
])
def test_rejects_ambiguous_objects_even_when_both_files_have_the_same_bytes(tmp_path, table, field, old, new):
    original, recovered = tmp_path / "original", tmp_path / "recovered"
    _current(original)
    with closing(sqlite3.connect(original)) as db, db:
        db.execute(f"UPDATE {table} SET {field}=replace({field}, ?, ?)", (old, new))
    shutil.copyfile(original, recovered)
    for comparison in (None, recovered):
        with pytest.raises(check.BackupError, match="Duplicate field"):
            check.check_backup(original, comparison)


@pytest.mark.parametrize("damage", ["too many receipts", "stored mutation", "stored version", "unsaved revision", "binary report"])
def test_stored_data_inconsistent_with_accepted_writes_is_rejected(tmp_path, damage):
    path = tmp_path / "backup"
    _current(path)
    owner = rehearsal.OWNERS["sibling"]
    with closing(sqlite3.connect(path)) as db, db:
        if damage == "too many receipts":
            # This learner's two revisions predate migration. Three accepted later edits are impossible.
            for idx in range(3):
                db.execute("INSERT INTO profile_changes VALUES (?,?,?)",
                           (owner, f"33333333-3333-4333-8333-{idx:012d}", "a" * 64))
        elif damage == "binary report":
            db.execute("UPDATE practice SET entry=CAST(entry AS BLOB) WHERE owner=?", (owner,))
        else:
            changes = {"stored mutation": {"mutationId": rehearsal.NEW_LESSON}, "stored version": {"versionToken": "c" * 32},
                       "unsaved revision": {"revision": 0}}[damage]
            body = rehearsal.PROFILE | changes
            db.execute("UPDATE preferences SET revision=?,data=? WHERE owner=?",
                       (body["revision"], json.dumps(body), owner))
    with pytest.raises(check.BackupError):
        check.check_backup(path)


@pytest.mark.parametrize("target", ["original", "recovered"])
def test_comparison_detects_an_input_path_retargeted_during_read(tmp_path, monkeypatch, target):
    original, recovered = tmp_path / "original", tmp_path / "recovered"
    _current(original)
    shutil.copyfile(original, recovered)
    alias = tmp_path / "selected"
    selected = tmp_path / target
    other = recovered if selected == original else original
    alias.symlink_to(selected)
    snapshot = check._snapshot
    calls = 0

    def retarget(db):
        nonlocal calls
        calls += 1
        result = snapshot(db)
        if calls == 2:
            alias.unlink()
            alias.symlink_to(other)
        return result

    monkeypatch.setattr(check, "_snapshot", retarget)
    with pytest.raises(check.BackupError, match="changed during verification"):
        check.check_backup(alias if target == "original" else original, alias if target == "recovered" else recovered)
