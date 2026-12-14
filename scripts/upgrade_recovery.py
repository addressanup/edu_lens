"""Reconcile the disposable database used by the packaged Android upgrade rehearsal."""

import hashlib
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .check_record_backup import BackupError, BackupMismatch, check_backup
    from .rehearse_recovery import _backup
else:
    from check_record_backup import BackupError, BackupMismatch, check_backup
    from rehearse_recovery import _backup


class RecoveryError(RuntimeError):
    """An operator-facing reason a synthetic stage could not be verified."""


def _require(ok, message):
    if not ok:
        raise RecoveryError(message)


@contextmanager
def _stage():
    # SQLite, path and validation exceptions can contain private fixture values.
    try:
        yield
    except RecoveryError:
        raise
    except (BackupError, OSError, sqlite3.Error, TypeError, ValueError, RuntimeError):
        raise RecoveryError("Could not verify the private recovery files.") from None


def _sha(path):
    _require(path.is_file() and not path.is_symlink(), "Expected a standalone recovery file.")
    _require(not any(os.path.lexists(str(path) + suffix) for suffix in ("-shm", "-wal", "-journal")),
             "Close the rehearsal database before taking a snapshot.")
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _freeze(source, destination):
    signature = _sha(source)
    _backup(source, destination)
    check_backup(source, compare=destination, expected_sha256=signature, compare_sha256=_sha(destination))
    return signature


def _reconcile(frozen, restored, owner, baseline):
    # Only this temporary upgrade uses a single atomic upload after the checkpoint.
    # The previous app must have queued one new lesson, a UUID deletion, a flag and preferences.
    with closing(sqlite3.connect(restored.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("ATTACH DATABASE ? AS saved", (frozen.as_uri() + "?mode=ro&immutable=1",))
        db.execute("BEGIN IMMEDIATE")
        delta = db.execute("""
            SELECT count(*),
                sum(o.lesson_id IS NULL AND n.lesson_id NOT LIKE 'legacy-%' AND n.entry IS NOT NULL AND n.flagged=0),
                sum(o.entry IS NOT NULL AND n.lesson_id NOT LIKE 'legacy-%' AND n.entry IS NULL AND o.started=n.started),
                sum(o.entry=n.entry AND o.started=n.started AND o.flagged=0 AND n.flagged=1),
                min(n.changed), max(n.changed)
            FROM saved.practice AS n LEFT JOIN main.practice AS o USING(owner,lesson_id)
            WHERE n.owner=? AND n.changed>?
        """, (owner, baseline)).fetchone()
        _require(delta == (3, 1, 1, 1, baseline + 1, baseline + 1),
                 "The stale restore did not expose the expected save, deletion and flag.")
        # The old and new histories must share the same version *and* token. A version number alone
        # cannot distinguish independent branches of the same backup.
        shared = db.execute("""
            SELECT 1 FROM main.sync_history AS o JOIN saved.sync_history AS n USING(owner,version,token)
            WHERE o.owner=? AND o.version=? AND EXISTS (
                SELECT 1 FROM saved.sync_history WHERE owner=o.owner AND version=o.version+1
            )
        """, (owner, baseline)).fetchone()
        _require(shared is not None, "The candidate and checkpoint have different cursor histories.")

        db.execute("""
            INSERT OR REPLACE INTO main.practice(owner,lesson_id,started,entry,flagged,changed)
                SELECT owner,lesson_id,started,entry,flagged,changed FROM saved.practice
                WHERE owner=? AND changed>?
        """, (owner, baseline))
        db.execute("""
            INSERT INTO main.sync_history(owner,version,token)
                SELECT owner,version,token FROM saved.sync_history WHERE owner=? AND version>?
        """, (owner, baseline))
        # The rehearsal's initial profile was empty. Preserve the original write receipt and token
        # so an unacknowledged retry on the phone can be recognized after the restore.
        db.execute("""
            INSERT INTO main.preferences(owner,revision,data,version_token)
                SELECT owner,revision,data,version_token FROM saved.preferences WHERE owner=? AND revision=1
        """, (owner,))
        db.execute("""
            INSERT INTO main.profile_changes(owner,mutation_id,fingerprint)
                SELECT owner,mutation_id,fingerprint FROM saved.profile_changes WHERE owner=?
        """, (owner,))


class RecoveryFixture:
    """Owns a new private directory. Stop the fixture's record service before each database step."""

    def __init__(self, directory: Path):
        self._directory = Path(directory).absolute()
        with _stage():
            self._directory.mkdir(mode=0o700)
        self.candidate = self._directory / "candidate.sqlite3"
        self.restored = self._directory / "restored.sqlite3"
        self._checkpoint = self._directory / "checkpoint.sqlite3"
        self._frozen = self._directory / "frozen.sqlite3"
        self._checkpoint_sha = None
        self._frozen_sha = None

    def checkpoint(self):
        with _stage(), TemporaryDirectory(dir=self._directory) as temp:
            _require(self._checkpoint_sha is None, "The upgrade checkpoint already exists.")
            snapshot = Path(temp) / "before.sqlite3"
            _freeze(self.candidate, snapshot)
            signature = _sha(snapshot)
            checked = check_backup(snapshot, expected_sha256=signature)
            _require(checked["sourceSchema"] == 2 and checked["learners"] == 1 and checked["reports"] == 3
                     and checked["flagged"] == checked["deletions"] == checked["preferences"] == checked["receipts"] == 0,
                     "The packaged upgrade requires one seeded learner with three confirmed lessons.")
            with closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                self._owner, self._cursor = db.execute("SELECT owner,max(changed) FROM practice GROUP BY owner").fetchone()
            os.link(snapshot, self._checkpoint)
            self._checkpoint_sha = signature

    def recover(self):
        with _stage(), TemporaryDirectory(dir=self._directory) as temp:
            _require(self._checkpoint_sha is not None, "Take the pre-write checkpoint before recovery.")
            _require(not os.path.lexists(self.restored) and not os.path.lexists(self._frozen),
                     "This rehearsal already has a recovery file.")
            _require(_sha(self._checkpoint) == self._checkpoint_sha, "The pre-write checkpoint changed.")
            frozen, working = (Path(temp) / f"{step}.sqlite3" for step in ("candidate", "working"))
            original_sha = _freeze(self.candidate, frozen)
            frozen_sha = _sha(frozen)
            start = time.perf_counter()
            _backup(self._checkpoint, working)
            working_sha = _sha(working)
            check_backup(self._checkpoint, compare=working, expected_sha256=self._checkpoint_sha, compare_sha256=working_sha)
            restored_at = time.perf_counter()
            try:
                check_backup(frozen, compare=working, expected_sha256=frozen_sha, compare_sha256=working_sha)
            except BackupMismatch:
                pass  # An invalid or unreadable file must still stop the rehearsal.
            else:
                raise RecoveryError("The old backup unexpectedly matched the candidate.")
            _reconcile(frozen, working, self._owner, self._cursor)
            checked = check_backup(frozen, compare=working, expected_sha256=frozen_sha, compare_sha256=_sha(working))
            _require(checked["learners"] == 1 and checked["reports"] == 3 and
                     checked["deletions"] == checked["flagged"] == checked["preferences"] == checked["receipts"] == 1,
                     "The reconciled learner history or preferences differ from the expected state.")
            _require(_sha(self._checkpoint) == self._checkpoint_sha and _sha(self.candidate) == original_sha
                     and _sha(frozen) == frozen_sha, "A recovery source changed during reconciliation.")
            finished = time.perf_counter()
            # Publish only the fully compared working copy. Refuse to replace already-opened files.
            os.link(frozen, self._frozen)
            try:
                os.link(working, self.restored)
            except OSError:
                self._frozen.unlink()
                raise
            self._frozen_sha, self._candidate_sha = frozen_sha, original_sha
            return {"outcome": "passed", "migrationStartsCompared": 2, "staleBackupRejected": True,
                    "reports": checked["reports"], "flagged": checked["flagged"], "deletions": checked["deletions"],
                    "preferences": checked["preferences"], "receipts": checked["receipts"], "cursors": checked["cursors"],
                    "changedReportsReconciled": 3, "sourcesPreserved": True,
                    "restoreMs": round((restored_at - start) * 1000, 2),
                    "reconcileAndVerifyMs": round((finished - restored_at) * 1000, 2)}

    def verify_final(self, token):
        """Check even the older cursors and receipts that a full client read cannot see."""
        with _stage(), TemporaryDirectory(dir=self._directory) as temp:
            _require(self._frozen_sha is not None and _sha(self._frozen) == self._frozen_sha,
                     "A verified frozen candidate is required after replay.")
            expected = Path(temp) / "expected.sqlite3"
            _backup(self._frozen, expected)
            # The only new edit is a flag on the one untouched timestamp-keyed lesson.
            # Use the new token observed on the wire, never a value read from the restored file.
            version = self._cursor + 2
            with closing(sqlite3.connect(expected)) as db, db:
                changed = db.execute("""
                    UPDATE practice SET flagged=1, changed=?
                    WHERE owner=? AND lesson_id LIKE 'legacy-%' AND entry IS NOT NULL AND flagged=0
                """, (version, self._owner)).rowcount
                _require(changed == 1, "Expected one unflagged legacy lesson before the recovery edit.")
                db.execute("INSERT INTO sync_history(owner,version,token) VALUES (?,?,?)", (self._owner, version, token))
            checked = check_backup(expected, compare=self.restored, expected_sha256=_sha(expected),
                                   compare_sha256=_sha(self.restored))
            _require(_sha(self._frozen) == self._frozen_sha and _sha(self.candidate) == self._candidate_sha
                     and _sha(self._checkpoint) == self._checkpoint_sha, "A recovery source changed during replay.")
            return {"outcome": "passed", "cursors": checked["cursors"], "receipts": checked["receipts"],
                    "changedReports": changed}
