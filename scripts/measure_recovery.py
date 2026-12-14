"""Measure SQLite restore, client retries and verification against a generated multi-learner backup."""

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.check_record_backup import BackupError, check_backup
from scripts.measure_history import params, report, summary
from scripts.rehearse_recovery import ReconciliationError, _backup, _equal, _server
from src.api import record_store


def _entries(learner, count):
    return [report(learner * count + index) for index in range(count)]


def _edits(learner, entries):
    mutation = str(UUID(int=learner + 1, version=4))
    return {"removed": [entries[0]["lessonId"]], "flagged": [entries[1]["lessonId"]],
            "profile": {"revision": 0, "mutationId": mutation, "language": "English",
                        "stage": ("Primary school", "Middle school", "High school")[learner % 3],
                        "goal": "Review later", "support": ("Spoken only", "Slower speech")[learner % 2]}}


def _seed(path, keys, count):
    checkpoints = {}
    with _server(path, keys) as sync:
        for learner in keys:
            entries = _entries(learner, count)
            state = None
            for start in range(0, count, 100):
                state = sync(learner, {"entries": entries[start:start + 100]}, params(state))
            before_edits = params(state)
            committed = sync(learner, _edits(learner, entries), before_edits)
            _equal("acknowledged preference", committed["profileAccepted"], True)
            _equal("updated cursor", committed["cursor"], (count + 99) // 100 + 1)
            checkpoints[learner] = before_edits, committed
    return checkpoints


def _check_replays(path, keys, count, checkpoints):
    with _server(path, keys) as sync:
        for learner in keys:
            entries = _entries(learner, count)
            edits = _edits(learner, entries)
            before_edits, committed = checkpoints[learner]
            # The first reply was lost. The restored process receives the same mutation
            # and the phone's original cursor. It must issue the same acknowledgement.
            _equal("lost reply replay", sync(learner, edits, before_edits), committed)
            current = sync(learner)
            expected_profile = {k: v for k, v in edits["profile"].items() if k != "mutationId"}
            expected_profile.update(revision=1, versionToken=committed["profile"]["versionToken"])
            expected = {"format": 4, "fullSnapshot": True,
                        "entries": sorted(entries[1:], key=lambda e: (-e["started"], e["lessonId"])),
                        "flagged": edits["flagged"], "removed": edits["removed"], "reviewDeleted": [],
                        "legacyDeleteTokens": {}, "unconfirmedRemovals": [],
                        "cursor": committed["cursor"], "syncToken": committed["syncToken"],
                        "profileAccepted": False, "profile": expected_profile}
            _equal("recovered history and preferences", current, expected)
            _equal("caught-up client", sync(learner, cursor=params(committed)),
                   expected | {"fullSnapshot": False, "entries": [], "flagged": [], "removed": []})


def measure(learners=10, reports_per_learner=250, repeats=3):
    if learners < 1 or reports_per_learner < 2 or repeats < 1:
        raise ValueError("Use at least one learner, two reports per learner and one repetition.")
    keys = {i: f"fictional-recovery-measurement-only-learner-{i}" for i in range(learners)}
    timings = {"restoreAndOpen": [], "verifyRestore": [], "replayAndRead": [], "verifyAfterReplay": []}
    expected_counts = {"learners": learners, "reports": learners * (reports_per_learner - 1),
                       "flagged": learners, "deletions": learners, "preferences": learners, "receipts": learners,
                       "cursors": learners * min((reports_per_learner + 99) // 100 + 1, 256)}
    with TemporaryDirectory(prefix="edulens-scale-recovery-") as work:
        directory = Path(work).resolve()
        source, frozen = directory / "source.sqlite3", directory / "frozen.sqlite3"
        checkpoints = _seed(source, keys, reports_per_learner)
        _backup(source, frozen)
        backup_bytes = frozen.stat().st_size
        for _ in range(repeats):
            with TemporaryDirectory(dir=directory) as trial:
                recovery = Path(trial) / "recovered.sqlite3"
                start = time.perf_counter()
                _backup(frozen, recovery)
                with record_store.connection(recovery):
                    pass
                opened = time.perf_counter()
                # Compare before replay too. A retry can repair a lost flag or deletion.
                result = check_backup(frozen, compare=recovery)
                for field, expected in expected_counts.items():
                    _equal(f"recovered {field} count", result[field], expected)
                verified = time.perf_counter()
                _check_replays(recovery, keys, reports_per_learner, checkpoints)
                replayed = time.perf_counter()
                check_backup(frozen, compare=recovery)
                compared = time.perf_counter()
                for name, seconds in (("restoreAndOpen", opened - start), ("verifyRestore", verified - opened),
                                      ("replayAndRead", replayed - verified), ("verifyAfterReplay", compared - replayed)):
                    timings[name].append(seconds * 1000)
    return {"outcome": "passed", "fixture": "synthetic", "sourceSchema": result["sourceSchema"],
            "reportsSeededPerLearner": reports_per_learner, "repeats": repeats, "backupBytes": backup_bytes,
            **expected_counts, "retriesVerified": learners * repeats,
            "timingsMs": {name: summary(values) for name, values in timings.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--learners", type=int, default=10)
    parser.add_argument("--reports-per-learner", type=int, default=250)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    try:
        metrics = measure(args.learners, args.reports_per_learner, args.repeats)
    except (BackupError, ReconciliationError) as error:
        print(f"Recovery measurement failed. {error}", file=sys.stderr)
        return 1
    except ValueError:
        print("Invalid recovery workload. Use positive counts and at least two reports per learner.", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error):
        print("Recovery measurement failed while accessing the synthetic backup.", file=sys.stderr)
        return 1
    print(json.dumps(metrics, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
