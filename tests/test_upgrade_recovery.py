import hashlib
import json
import sqlite3
from contextlib import closing
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from scripts import upgrade_recovery
from scripts.check_record_backup import check_backup
from scripts.measure_history import create_record_app, report, sync
from scripts.packaged_upgrade import PROFILE, seed_history
from scripts.upgrade_recovery import RecoveryError, RecoveryFixture

KEY = "generated-for-the-private-packaged-database-test-only"


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    fixture = RecoveryFixture(tmp_path / "rehearsal")
    monkeypatch.setenv("EDULENS_RECORD_KEY_HASHES", hashlib.sha256(KEY.encode()).hexdigest())
    monkeypatch.setenv("EDULENS_RECORD_DB", str(fixture.candidate))

    def service():
        client = TestClient(create_record_app(), client=("127.0.0.1", 12345))
        client.headers["Authorization"] = "Bearer " + KEY
        client.params = httpx.QueryParams({"format": 4})
        return client

    with service() as client:
        rows = seed_history(client)
        baseline, _ = sync(client)
    fixture.checkpoint()
    queued = {"entries": [report(2)], "removed": [rows[2]["lessonId"]], "flagged": [rows[0]["lessonId"]],
              "profile": PROFILE | {"revision": 0, "mutationId": str(uuid4())}}
    return fixture, service, baseline, queued


def test_three_build_rehearsal_reconciles_a_stale_database_and_preserves_retry_lineage(seeded, monkeypatch):
    fixture, service, baseline, queued = seeded
    with service() as client:
        cut, _ = sync(client, baseline, **queued)
        expected, _ = sync(client)
    frozen_bytes = fixture.candidate.read_bytes()
    result = fixture.recover()
    assert fixture.candidate.read_bytes() == frozen_bytes
    assert result == {"outcome": "passed", "migrationStartsCompared": 2, "staleBackupRejected": True,
                      "reports": 3, "flagged": 1, "deletions": 1, "preferences": 1, "receipts": 1,
                      "cursors": 3, "changedReportsReconciled": 3, "sourcesPreserved": True,
                      "restoreMs": result["restoreMs"], "reconcileAndVerifyMs": result["reconcileAndVerifyMs"]}
    assert result["restoreMs"] >= 0 and result["reconcileAndVerifyMs"] >= 0
    assert check_backup(fixture.candidate, compare=fixture.restored)["outcome"] == "passed"
    output = json.dumps(result)
    for secret in (KEY, baseline["syncToken"], queued["profile"]["mutationId"], queued["removed"][0],
                   str(fixture.candidate.parent)):
        assert secret not in output
    monkeypatch.setenv("EDULENS_RECORD_DB", str(fixture.restored))
    with service() as client:
        actual, _ = sync(client)
        assert actual == expected
        assert sync(client, baseline, **queued)[0] == cut
        assert sync(client)[0] == expected
        # This edit waited on the phone throughout recovery. A later retry must keep revision 2.
        change = expected["profile"] | {"support": "Spoken only", "mutationId": str(uuid4())}
        accepted, _ = sync(client, expected, profile=change)
        assert accepted["profileAccepted"] and accepted["profile"]["revision"] == 2
        assert sync(client, expected, profile=change)[0] == accepted
        assert sync(client, accepted)[0]["entries"] == []
    assert fixture.candidate.read_bytes() == frozen_bytes
    with pytest.raises(RecoveryError, match="already has a recovery file"):
        fixture.recover()
    with service() as client:
        assert sync(client)[0]["profile"]["revision"] == 2


@pytest.mark.parametrize("missing", ["entries", "removed", "flagged", "profile"])
def test_restore_requires_all_four_committed_edits_before_publishing(seeded, missing):
    fixture, service, baseline, queued = seeded
    del queued[missing]
    with service() as client:
        sync(client, baseline, **queued)
    with pytest.raises(RecoveryError):
        fixture.recover()
    assert not fixture.restored.exists()


@pytest.mark.parametrize("damage", ["old cursor", "new cursor", "missing receipt", "unchanged body", "version"])
def test_recovery_rejects_missing_or_divergent_branch_data(seeded, damage):
    fixture, service, baseline, queued = seeded
    with service() as client:
        sync(client, baseline, **queued)
    with closing(sqlite3.connect(fixture.candidate)) as db, db:
        if damage == "old cursor":
            db.execute("UPDATE sync_history SET token=lower(hex(randomblob(16))) WHERE version=?", (baseline["cursor"],))
        elif damage == "new cursor":
            db.execute("DELETE FROM sync_history WHERE version>?", (baseline["cursor"],))
        elif damage == "missing receipt":
            db.execute("DELETE FROM profile_changes")
        elif damage == "unchanged body":
            db.execute("UPDATE practice SET entry=json_set(entry, '$.seconds', 222) WHERE changed<=? AND flagged=0",
                       (baseline["cursor"],))
        else:
            db.execute("UPDATE preferences SET revision=2, data=json_set(data, '$.revision', 2)")
    frozen_bytes = fixture.candidate.read_bytes()
    with pytest.raises(RecoveryError):
        fixture.recover()
    assert fixture.candidate.read_bytes() == frozen_bytes
    assert not fixture.restored.exists()


@pytest.mark.parametrize("damage", ["checkpoint", "candidate journal", "occupied result"])
def test_recovery_preserves_inputs_if_a_source_or_destination_changes(seeded, damage):
    fixture, service, baseline, queued = seeded
    with service() as client:
        sync(client, baseline, **queued)
    if damage == "checkpoint":
        with closing(sqlite3.connect(fixture._checkpoint)) as db, db:
            db.execute("UPDATE practice SET flagged=1")
    elif damage == "candidate journal":
        fixture.candidate.with_suffix(".sqlite3-wal").touch()
    else:
        fixture.restored.write_bytes(b"another private copy")
    with pytest.raises(RecoveryError):
        fixture.recover()
    if damage == "occupied result":
        assert fixture.restored.read_bytes() == b"another private copy"
    else:
        assert not fixture.restored.exists()


def test_recovery_keeps_unverified_partial_work_private_then_allows_a_retry(seeded, monkeypatch):
    fixture, service, baseline, queued = seeded
    with service() as client:
        sync(client, baseline, **queued)
    reconcile = upgrade_recovery._reconcile

    def lose_receipt(frozen, working, owner, baseline):
        reconcile(frozen, working, owner, baseline)
        with closing(sqlite3.connect(working)) as db, db:
            db.execute("DELETE FROM profile_changes")

    with monkeypatch.context() as patch:
        patch.setattr(upgrade_recovery, "_reconcile", lose_receipt)
        with pytest.raises(RecoveryError):
            fixture.recover()
    assert not fixture.restored.exists()
    assert {p.name for p in fixture.candidate.parent.iterdir()} == {"candidate.sqlite3", "checkpoint.sqlite3"}
    assert fixture.recover()["sourcesPreserved"]


def test_recovery_requires_a_fresh_private_directory_and_an_explicit_checkpoint(tmp_path):
    existing = tmp_path / "existing"
    existing.mkdir()
    record = existing / "customer.sqlite3"
    record.write_bytes(b"untouched test sentinel")
    with pytest.raises(RecoveryError):
        RecoveryFixture(existing)
    assert record.read_bytes() == b"untouched test sentinel"
    fixture = RecoveryFixture(tmp_path / "new")
    with pytest.raises(RecoveryError, match="pre-write checkpoint"):
        fixture.recover()
    assert not fixture.restored.exists()


def test_a_stale_backup_must_actually_fail_comparison_before_reconciliation(seeded):
    fixture, *_ = seeded
    with pytest.raises(RecoveryError, match="unexpectedly matched"):
        fixture.recover()
    assert not fixture.restored.exists()
    with pytest.raises(RecoveryError):
        fixture.verify_final("a" * 32)


@pytest.mark.parametrize("damage", ["past cursor", "lost receipt", "different token", "candidate changed", "checkpoint changed"])
def test_offline_comparison_after_phone_replay_checks_invisible_history(seeded, monkeypatch, damage):
    fixture, service, baseline, queued = seeded
    with service() as client:
        sync(client, baseline, **queued)
        before, _ = sync(client)
    fixture.recover()
    monkeypatch.setenv("EDULENS_RECORD_DB", str(fixture.restored))
    with service() as client:
        older = before["entries"][-1]
        edit = {"entries": [older], "flagged": [older["lessonId"]]}
        sync(client, before, **edit)
        sync(client, before, **edit)
        confirmed, _ = sync(client)
    token = confirmed["syncToken"]
    assert fixture.verify_final(token) == {"outcome": "passed", "cursors": 4, "receipts": 1, "changedReports": 1}
    with closing(sqlite3.connect(fixture.restored)) as db, db:
        if damage == "past cursor":
            db.execute("DELETE FROM sync_history WHERE version=1")
        elif damage == "lost receipt":
            db.execute("DELETE FROM profile_changes")
        elif damage == "different token":
            token = "f" * 32
        elif damage == "candidate changed":
            fixture.candidate.write_bytes(b"changed")
        else:
            fixture._checkpoint.write_bytes(b"changed")
    if damage in ("past cursor", "lost receipt"):
        with service() as client:
            assert sync(client)[0] == confirmed
    with pytest.raises(RecoveryError):
        fixture.verify_final(token)
