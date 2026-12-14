import json
import os
import socket
import sqlite3
import sys
from contextlib import closing
from functools import partial
from tempfile import TemporaryDirectory

import pytest

from scripts import rehearse_recovery as rehearsal


def test_rehearsal_is_offline_and_ignores_configured_paths(tmp_path, monkeypatch):
    configured = tmp_path / "outside-the-rehearsal.sqlite3"
    configured.write_text("This fixture must never be opened as a database.")
    monkeypatch.setenv("EDULENS_RECORD_DB", str(configured))
    monkeypatch.setenv("EDULENS_RECORD_KEY_HASHES", "unrelated-test-configuration")
    monkeypatch.setattr(rehearsal, "TemporaryDirectory", partial(TemporaryDirectory, dir=tmp_path))

    def reject_network(*args):
        pytest.fail("The recovery rehearsal opened a network connection")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    result = rehearsal.run_rehearsal()
    restore, reconcile = result.pop("restoreMs"), result.pop("reconcileAndVerifyMs")
    assert restore >= 0 and reconcile >= 0
    assert result.pop("restoreAndReconcileMs") == pytest.approx(restore + reconcile, abs=.011)
    assert result == {"outcome": "passed", "learners": 2, "migrationStartsCompared": 2,
                      "staleBackupRejected": True, "reconnectsPerLearner": 2, "confirmedReports": 4,
                      "pendingWrites": 0, "heldForReview": 1,
                      "interruptedReconciliationsRolledBack": 1, "postRestoreRepliesLost": 1}
    assert list(tmp_path.iterdir()) == [configured]
    assert configured.read_text() == "This fixture must never be opened as a database."


def _commit_part_of_recovery_then_exit(_frozen, recovery, _baseline):
    with closing(sqlite3.connect(recovery)) as db, db:
        db.execute("UPDATE practice SET flagged=0")
    os._exit(73)


def test_recovery_rejects_a_partially_committed_transaction(monkeypatch):
    monkeypatch.setattr(rehearsal, "_crash_during_reconciliation", _commit_part_of_recovery_then_exit)
    with pytest.raises(rehearsal.BackupError, match="Mismatch in reports"):
        rehearsal.run_rehearsal()


def test_recovery_rejects_premature_journal_acknowledgement(tmp_path, monkeypatch):
    journal = tmp_path / "sibling"
    journal.write_text('{"pending":{"flagged":["legacy-5"]},"cursor":{}}')
    replay = rehearsal._reconnect

    def faulty_acknowledgement(path, learner, sync):
        try:
            return replay(path, learner, sync)
        finally:
            path.write_text('{"pending":{}}')

    monkeypatch.setattr(rehearsal, "_reconnect", faulty_acknowledgement)
    with pytest.raises(rehearsal.ReconciliationError, match="pending journal"):
        rehearsal._lose_replay_acknowledgement(journal, lambda *_: None)


@pytest.mark.parametrize("damage", ["omit later save", "resurrect deletion", "lose receipt"])
def test_mismatches_fail_the_command_and_clean_up(damage, tmp_path, monkeypatch, capsys):
    reconcile = rehearsal._reconcile

    def faulty_reconciliation(frozen, recovery, baseline):
        reconcile(frozen, recovery, baseline)
        with closing(sqlite3.connect(recovery)) as db, db:
            owner = rehearsal.OWNERS["primary"]
            if damage == "omit later save":
                db.execute("DELETE FROM practice WHERE owner=? AND lesson_id=?", (owner, rehearsal.NEW_LESSON))
            elif damage == "resurrect deletion":
                report = dict(rehearsal._report(20, "legacy-20", 20))
                del report["lessonId"]
                db.execute("UPDATE practice SET entry=? WHERE owner=? AND lesson_id='legacy-20'", (json.dumps(report), owner))
            else:
                db.execute("DELETE FROM profile_changes WHERE owner=?", (owner,))

    monkeypatch.setattr(rehearsal, "_reconcile", faulty_reconciliation)
    monkeypatch.setattr(rehearsal, "TemporaryDirectory", partial(TemporaryDirectory, dir=tmp_path))
    monkeypatch.setattr(sys, "argv", ["rehearse_recovery.py"])
    assert rehearsal.main() == 1
    output = capsys.readouterr()
    assert output.out == "" and "Recovery rehearsal failed. Mismatch" in output.err
    assert list(tmp_path.iterdir()) == []


def test_cli_rejects_an_external_database(tmp_path, monkeypatch):
    target = tmp_path / "provided.sqlite3"
    monkeypatch.setattr(sys, "argv", ["rehearse_recovery.py", "--database", str(target)])
    with pytest.raises(SystemExit) as exit_status:
        rehearsal.main()
    assert exit_status.value.code == 2 and not target.exists()
