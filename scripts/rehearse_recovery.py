"""Rehearse a learner-record rollback with generated data, entirely inside a temporary directory."""

import argparse
import hashlib
import json
import multiprocessing
import os
import sqlite3
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.check_record_backup import BackupError, check_backup
from src.api import learning_records, record_store

KEYS = {learner: f"recovery-rehearsal-only-fictional-learner-{learner}" for learner in ("primary", "sibling")}
OWNERS = {learner: hashlib.sha256(key.encode()).hexdigest() for learner, key in KEYS.items()}
PROFILE = {"stage": "High school", "language": "English", "goal": "Review later", "support": "Spoken only", "revision": 2}
NEW_LESSON = "12345678-1234-4123-8123-000000000090"


class ReconciliationError(RuntimeError):
    """An observed state disagrees with the rehearsal's independent expectation."""


def _equal(label, actual, expected):
    if actual != expected:
        raise ReconciliationError(f"Mismatch in {label}")


def _report(stamp, lesson_id, seconds):
    return {"lessonId": lesson_id, "started": stamp, "seconds": seconds, "source": "glasses",
            "questions": 2, "answers": 1, "cues": 0, "guided": False,
            "check": {"item": 0, "result": "matched", "reasoningStatus": "valid"}}


def _backup(source, destination):
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as old, closing(sqlite3.connect(destination)) as new:
        old.backup(new)
        _equal("backup integrity", new.execute("PRAGMA integrity_check").fetchall(), [("ok",)])


def _seed(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE practice(owner TEXT, started INTEGER, entry TEXT, flagged INTEGER DEFAULT 0,
                changed INTEGER DEFAULT 0, PRIMARY KEY(owner, started));
            CREATE INDEX practice_changes ON practice(owner, changed);
            CREATE TABLE preferences(owner TEXT PRIMARY KEY, revision INTEGER, data TEXT);
            CREATE TABLE sync_history(owner TEXT, version INTEGER, token TEXT, PRIMARY KEY(owner, version));
        """)
        for learner, owner in OWNERS.items():
            for stamp, flagged in ((10, 1), (20, 0)):
                body = _report(stamp, f"legacy-{stamp}", stamp)
                del body["lessonId"]
                db.execute("INSERT INTO practice VALUES (?,?,?,?,?)", (owner, stamp, json.dumps(body), flagged, 2))
            db.execute("INSERT INTO practice VALUES (?,5,NULL,0,2)", (owner,))
            db.execute("INSERT INTO preferences VALUES (?,?,?)", (owner, PROFILE["revision"], json.dumps(PROFILE)))
            db.execute("INSERT INTO sync_history VALUES (?,2,?)", (owner, ("a" if learner == "primary" else "b") * 32))


@contextmanager
def _server(path, keys=None):
    # Supply the fixture's own database and credentials. Requests stay in this process.
    if keys is None:
        keys = KEYS
    owners = (hashlib.sha256(key.encode()).hexdigest() for key in keys.values())
    env = {"EDULENS_RECORD_DB": str(path), "EDULENS_RECORD_KEY_HASHES": ",".join(owners)}
    app = FastAPI()
    app.include_router(learning_records.router)
    with patch.object(learning_records, "os", SimpleNamespace(environ=env)), TestClient(app, client=("127.0.0.1", 1)) as api:
        def sync(learner, body=None, cursor=None):
            params = {"format": 4, **(cursor or {})}
            reply = api.post("/api/v1/learning-record/sync", params=params, json=body or {},
                             headers={"Authorization": "Bearer " + keys[learner]})
            _equal("record response status", reply.status_code, 200)
            result = reply.json()
            _equal("record protocol", result["format"], 4)
            return result

        yield sync


def _verify_history(label, state, entries, flagged, deleted, profile):
    _equal(f"{label} reports and scores", sorted(state["entries"], key=lambda r: r["lessonId"]),
           sorted(entries, key=lambda r: r["lessonId"]))
    _equal(f"{label} flags", sorted(state["flagged"]), sorted(flagged))
    _equal(f"{label} legacy deletions", sorted(state["reviewDeleted"]), sorted(deleted))
    _equal(f"{label} UUID deletions", state["removed"], [])
    _equal(f"{label} preferences", {k: v for k, v in state["profile"].items() if k != "versionToken"}, profile)


def _reconcile(frozen, recovery, baseline, *, after_learner=None):
    """The frozen candidate and verified backup are from one controlled synthetic branch."""
    with closing(sqlite3.connect(recovery.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("ATTACH DATABASE ? AS saved", (frozen.as_uri() + "?mode=ro",))
        db.execute("BEGIN IMMEDIATE")
        for learner, owner in OWNERS.items():
            db.execute("""INSERT OR REPLACE INTO practice(owner,lesson_id,started,entry,flagged,changed)
                SELECT owner,lesson_id,started,entry,flagged,changed FROM saved.practice
                WHERE owner=? AND changed>?""", (owner, baseline[learner]["cursor"]))
            # Restore the candidate's exact profile versions, write receipts and cursor lineage.
            # An independent migration of the same old backup generates fresh profile tokens.
            for table in ("preferences", "profile_changes", "sync_history"):
                db.execute(f"DELETE FROM {table} WHERE owner=?", (owner,))
                db.execute(f"INSERT INTO {table} SELECT * FROM saved.{table} WHERE owner=?", (owner,))
            if after_learner is not None:
                after_learner()


def _crash_during_reconciliation(frozen, recovery, baseline):
    # The child owns the open transaction. Skip context-manager cleanup to model a lost process.
    _reconcile(frozen, recovery, baseline, after_learner=lambda: os._exit(73))


def _verify_interrupted_reconciliation(frozen, recovery, baseline, directory):
    before, after = directory / "before-crash.sqlite3", directory / "after-crash.sqlite3"
    _backup(recovery, before)
    worker = multiprocessing.get_context("spawn").Process(
        target=_crash_during_reconciliation, args=(frozen, recovery, baseline))
    worker.start()
    try:
        worker.join(30)
        _equal("recovery process stopped during the transaction", worker.exitcode, 73)
    finally:
        if worker.is_alive():
            worker.kill()
            worker.join()
        worker.close()
    # Reopen the private working database so SQLite can recover its rollback journal.
    # Export its resulting state into a standalone file for the read-only comparison.
    with record_store.connection(recovery) as restarted, closing(sqlite3.connect(after)) as copy:
        restarted.backup(copy)
    check_backup(before, compare=after)


def _reconnect(journal_path, learner, sync):
    journal = json.loads(journal_path.read_text())
    queued = journal["pending"]
    reply = sync(learner, queued, journal["cursor"])
    if "profile" in queued:
        _equal("queued preference acknowledgement", reply["profileAccepted"], True)
    _equal("unconfirmed deletions during replay", reply["unconfirmedRemovals"], [])
    for entry in queued.get("entries", []):
        if entry["lessonId"] in reply["reviewDeleted"]:
            journal["review"][entry["lessonId"]] = entry
    journal["cursor"] = {"since": reply["cursor"], "syncToken": reply["syncToken"]}
    journal["pending"] = {}
    journal_path.write_text(json.dumps(journal))
    return reply


def _lose_replay_acknowledgement(journal, sync):
    class ReplyLost(Exception):
        pass

    def drop_after_commit(learner, queued, cursor):
        sync(learner, queued, cursor)
        raise ReplyLost

    before = journal.read_bytes()
    try:
        _reconnect(journal, "sibling", drop_after_commit)
    except ReplyLost:
        _equal("pending journal after lost recovery reply", journal.read_bytes(), before)
    else:
        raise ReconciliationError("The recovery replay was acknowledged despite a lost reply")


def run_rehearsal():
    with TemporaryDirectory(prefix="edulens-synthetic-recovery-") as temp:
        directory = Path(temp).resolve()
        original, backup, candidate, frozen, recovery = (directory / f"{name}.sqlite3" for name in
                                                         ("original", "backup", "candidate", "frozen", "recovery"))
        _seed(original)
        _backup(original, backup)
        check_backup(backup)
        _backup(backup, candidate)
        base_rows = [_report(stamp, f"legacy-{stamp}", stamp) for stamp in (10, 20)]
        with _server(candidate) as sync:
            baseline = {learner: sync(learner) for learner in KEYS}
        with _server(candidate) as sync:
            for learner, snapshot in baseline.items():
                _verify_history("migration", snapshot, base_rows, ["legacy-10"], ["legacy-5"], PROFILE)
                _equal("second migration including tokens", sync(learner), snapshot)
            refused = sync("primary", {"removed": ["legacy-20"]})
            _equal("timestamp-only outgoing deletion", refused["unconfirmedRemovals"], ["legacy-20"])
            _equal("unproven outgoing deletion kept the server report", sync("primary"), baseline["primary"])
            later = _report(90, NEW_LESSON, 90)
            queued = {
                "primary": {"entries": [later], "removed": ["legacy-20"], "flagged": [NEW_LESSON],
                            "legacyDeleteTokens": {"legacy-20": baseline["primary"]["legacyDeleteTokens"]["legacy-20"]},
                            "profile": baseline["primary"]["profile"] | {"support": "Slower speech",
                                "mutationId": "22222222-2222-4222-8222-222222222222"}},
                "sibling": {"entries": [_report(5, "legacy-5", 91)], "flagged": ["legacy-20"],
                            "profile": baseline["sibling"]["profile"] | {"stage": "Middle school",
                                "mutationId": "33333333-3333-4333-8333-333333333333"}},
            }
            journals = {learner: directory / f"{learner}.json" for learner in KEYS}
            for learner, journal in journals.items():
                state = baseline[learner]
                journal.write_text(json.dumps({"pending": queued[learner], "review": {},
                                               "cursor": {"since": state["cursor"], "syncToken": state["syncToken"]}}))
            # The server commits the primary phone's request. Drop its response before the
            # journal can acknowledge it. The sibling's offline edit has never been sent.
            accepted = sync("primary", queued["primary"])
            _equal("proven deletion committed", accepted["unconfirmedRemovals"], [])
            expected = {learner: sync(learner) for learner in KEYS}
        _backup(candidate, frozen)
        primary_rows = [base_rows[0], later]
        primary_profile = PROFILE | {"support": "Slower speech", "revision": 3}
        _verify_history("frozen primary", expected["primary"], primary_rows, ["legacy-10", NEW_LESSON],
                        ["legacy-5", "legacy-20"], primary_profile)

        started = time.perf_counter()
        _backup(backup, recovery)
        with _server(recovery) as sync:
            stale = sync("primary")
        restore_seconds = time.perf_counter() - started
        ids = {row["lessonId"] for row in stale["entries"]}
        _equal("stale backup lacks the confirmed save", NEW_LESSON in ids, False)
        _equal("stale backup resurrected the deletion", "legacy-20" in ids, True)
        try:
            _verify_history("stale restore", stale, primary_rows, ["legacy-10", NEW_LESSON],
                            ["legacy-5", "legacy-20"], primary_profile)
        except ReconciliationError:
            pass
        else:
            raise ReconciliationError("Accepted the stale backup without reconciling later writes")
        _verify_interrupted_reconciliation(frozen, recovery, baseline, directory)
        started = time.perf_counter()
        _reconcile(frozen, recovery, baseline)
        # The independent file comparison includes old cursor tokens and mutation
        # receipts, which the current sync response does not expose.
        check_backup(frozen, compare=recovery)
        with _server(recovery) as sync:
            for learner in KEYS:
                _equal("recovered history, profile tokens and cursor", sync(learner), expected[learner])
        reconcile_seconds = time.perf_counter() - started

        with _server(recovery) as sync:
            _lose_replay_acknowledgement(journals["sibling"], sync)
            committed_sibling = sync("sibling")
            _verify_history("unacknowledged sibling", committed_sibling, base_rows, ["legacy-10", "legacy-20"],
                            ["legacy-5"], PROFILE | {"stage": "Middle school", "revision": 3})

        first = {}
        for reconnect in (1, 2):
            with _server(recovery) as sync:
                for learner, journal in journals.items():
                    response = _reconnect(journal, learner, sync)
                    final = sync(learner)
                    if learner == "primary":
                        _equal("lost reply replayed exactly once", final, expected[learner])
                    else:
                        _equal("post-restore reply replayed exactly once", final, committed_sibling)
                    persisted = json.loads(journal.read_text())
                    _equal("pending journal", persisted["pending"], {})
                    _equal("unresolved local copy", persisted["review"],
                           {"legacy-5": queued["sibling"]["entries"][0]} if learner == "sibling" else {})
                    if reconnect == 1:
                        first[learner] = final
                    else:
                        _equal("second reconnect", final, first[learner])
                        for field in ("entries", "flagged", "removed", "reviewDeleted"):
                            _equal(f"second reconnect delta {field}", response[field], [])
        # Verify what actually reached disk independently of the API projection and the fixture journals.
        with closing(sqlite3.connect(recovery.as_uri() + "?mode=ro", uri=True)) as db:
            _equal("final SQLite integrity", db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            _equal("database schema", db.execute("PRAGMA user_version").fetchone()[0], 2)
            for learner, owner in OWNERS.items():
                _equal("preference receipt count", db.execute("SELECT count(*) FROM profile_changes WHERE owner=?",
                                                              (owner,)).fetchone()[0], 1)
                rows = db.execute("SELECT lesson_id,entry,flagged FROM practice WHERE owner=?", (owner,)).fetchall()
                _equal("stored report bodies and flags",
                       {i: (json.loads(raw) | {"lessonId": i}, bool(flag)) for i, raw, flag in rows if raw is not None},
                       {r["lessonId"]: (r, r["lessonId"] in first[learner]["flagged"]) for r in first[learner]["entries"]})
                _equal("stored deletion markers", sorted(i for i, raw, _ in rows if raw is None),
                       sorted(first[learner]["reviewDeleted"]))
        local_states = [json.loads(path.read_text()) for path in journals.values()]
        return {"outcome": "passed", "learners": len(KEYS), "migrationStartsCompared": 2,
                "staleBackupRejected": True, "reconnectsPerLearner": 2,
                "confirmedReports": sum(len(state["entries"]) for state in first.values()),
                "pendingWrites": sum(bool(journal["pending"]) for journal in local_states),
                "heldForReview": sum(len(journal["review"]) for journal in local_states),
                "interruptedReconciliationsRolledBack": 1, "postRestoreRepliesLost": 1,
                "restoreMs": round(restore_seconds * 1000, 2),
                "reconcileAndVerifyMs": round(reconcile_seconds * 1000, 2),
                "restoreAndReconcileMs": round((restore_seconds + reconcile_seconds) * 1000, 2)}


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        print(json.dumps(run_rehearsal(), indent=2))
    except (BackupError, ReconciliationError, sqlite3.Error) as error:
        print(f"Recovery rehearsal failed. {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
