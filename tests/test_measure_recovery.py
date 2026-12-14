import json
import socket
import sqlite3
import sys
from contextlib import closing
from functools import partial
from tempfile import TemporaryDirectory

import pytest

from scripts import measure_recovery as benchmark


def test_multiple_restores_check_each_learner_and_ignore_external_config(monkeypatch, tmp_path):
    outside = tmp_path / "other.sqlite3"
    outside.write_bytes(b"unrelated")
    monkeypatch.setenv("EDULENS_RECORD_DB", str(outside))
    monkeypatch.setenv("EDULENS_RECORD_KEY_HASHES", "unrelated")
    monkeypatch.setattr(benchmark, "TemporaryDirectory", partial(TemporaryDirectory, dir=tmp_path))

    def reject_network(*_):
        pytest.fail("Synthetic recovery opened a network connection")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    result = benchmark.measure(learners=3, reports_per_learner=102, repeats=2)
    assert result.pop("backupBytes") > 0
    timings = result.pop("timingsMs")
    assert set(timings) == {"restoreAndOpen", "replayAndRead", "verifyRestore", "verifyAfterReplay"}
    assert all(0 <= times["min"] <= times["median"] <= times["max"] for times in timings.values())
    assert result == {"outcome": "passed", "fixture": "synthetic", "sourceSchema": 2,
                      "reportsSeededPerLearner": 102, "repeats": 2, "learners": 3, "reports": 303,
                      "flagged": 3, "deletions": 3, "preferences": 3, "receipts": 3, "cursors": 9,
                      "retriesVerified": 6}
    assert list(tmp_path.iterdir()) == [outside] and outside.read_bytes() == b"unrelated"


@pytest.mark.parametrize("damage", ["report", "flag", "deletion", "receipt", "preference token", "cursor"])
def test_refuses_damage_to_restored_file_before_any_retry(damage, monkeypatch):
    backup = benchmark._backup

    def copy_then_damage(source, destination):
        backup(source, destination)
        if destination.name == "recovered.sqlite3":
            with closing(sqlite3.connect(destination)) as db, db:
                sql = {"report": "UPDATE practice SET entry=json_set(entry, '$.seconds', 123) WHERE entry IS NOT NULL",
                       "flag": "UPDATE practice SET flagged=0 WHERE flagged=1",
                       "deletion": "DELETE FROM practice WHERE entry IS NULL",
                       "receipt": "DELETE FROM profile_changes",
                       "preference token": "UPDATE preferences SET version_token=lower(hex(randomblob(16)))",
                       "cursor": "DELETE FROM sync_history WHERE version=1"}
                db.execute(sql[damage])

    monkeypatch.setattr(benchmark, "_backup", copy_then_damage)
    monkeypatch.setattr(benchmark, "_check_replays", lambda *_: pytest.fail("Retry attempted before verifying restore"))
    with pytest.raises(benchmark.BackupError, match="Mismatch"):
        benchmark.measure(2, 5, 1)


def test_wrong_content_in_both_matching_files_fails_against_fixture(monkeypatch, capsys):
    backup = benchmark._backup

    def bad_frozen_snapshot(source, destination):
        backup(source, destination)
        if destination.name == "frozen.sqlite3":
            with closing(sqlite3.connect(destination)) as db, db:
                db.execute("UPDATE practice SET entry=json_set(entry, '$.seconds', 123) WHERE entry IS NOT NULL AND flagged=0")

    monkeypatch.setattr(benchmark, "_backup", bad_frozen_snapshot)
    monkeypatch.setattr(sys, "argv", ["measure_recovery.py", "--learners", "2", "--reports-per-learner", "5", "--repeats", "1"])
    assert benchmark.main() == 1
    output = capsys.readouterr()
    assert output.out == "" and output.err.strip() == "Recovery measurement failed. Mismatch in recovered history and preferences"


def test_counts_are_validated_and_cli_reports_only_aggregates(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["measure_recovery.py", "--learners", "2", "--reports-per-learner", "1"])
    assert benchmark.main() == 1
    assert "Invalid recovery workload" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["measure_recovery.py", "--learners", "1", "--reports-per-learner", "2", "--repeats", "1"])
    assert benchmark.main() == 0
    output = capsys.readouterr().out
    assert json.loads(output)["reports"] == 1
    assert all(word not in output for word in ("mutationId", "lessonId", "Bearer", "sqlite3", "versionToken", "syncToken"))
