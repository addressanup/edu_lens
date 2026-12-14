"""Private local record storage for one adult rehearsal candidate."""

import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
import sys
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from src.api import record_store

from .eval_evidence import fingerprint

DATABASE = "records.sqlite3"
KEYS = "learner-keys.txt"
MANIFEST = "workspace.json"
STOP_MANIFEST = "workspace.stopped.json"
_STATE_LOCK_SECONDS = 1.0


class WorkspaceError(ValueError):
    """A safe operator-facing error, without private file contents or paths."""


def _require(valid):
    if not valid:
        raise WorkspaceError("The private rehearsal workspace could not be verified.")


@contextmanager
def _safe_errors():
    try:
        yield
    except WorkspaceError:
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError):
        raise WorkspaceError("The private rehearsal workspace could not be verified.") from None


def _location(directory):
    path = Path(directory).absolute()
    _require(".." not in path.parts and path.name)
    # macOS itself routes temporary directories through these root-owned aliases.
    if sys.platform == "darwin" and path.parts[1] in ("var", "tmp"):
        root = Path("/") / path.parts[1]
        alias = Path("/private") / path.parts[1]
        if root.is_symlink() and root.lstat().st_uid == 0 and root.resolve(strict=True) == alias:
            path = alias.joinpath(*path.parts[2:])
    _require(not any(entry.is_symlink() for entry in (path, *path.parents)))
    return path


def _candidate_id(candidate):
    _require(isinstance(candidate, dict) and candidate.get("model") == "local-practice"
             and isinstance(candidate.get("rehearsalId"), str)
             and re.fullmatch("[0-9a-f]{32}", candidate["rehearsalId"]))
    return fingerprint(candidate)


def _private(info, directory=False):
    kind, mode = (stat.S_ISDIR, 0o700) if directory else (stat.S_ISREG, 0o600)
    _require(kind(info.st_mode) and stat.S_IMODE(info.st_mode) == mode and info.st_uid == os.getuid())
    _require(directory or info.st_nlink == 1)


def _locking():
    try:
        import fcntl
    except ImportError:
        raise WorkspaceError("Private rehearsal workspace locking requires macOS or Linux.") from None
    return fcntl


@contextmanager
def _directory(directory):
    if os.name != "posix":
        raise WorkspaceError("Private rehearsal workspace locking requires macOS or Linux.")
    with _safe_errors():
        fd = os.open(_location(directory), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with _safe_errors():
            _private(os.fstat(fd), directory=True)
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _exclusive(directory):
    fcntl = _locking()
    with _directory(directory) as fd:
        with _safe_errors():
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise WorkspaceError("The private rehearsal workspace is already in use.") from None
        yield fd


def _new_file(path, payload):
    fd = os.open(path, os.O_WRONLY | os.O_NOFOLLOW | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        os.fchmod(fd, 0o600)
        stream.write(payload)


@contextmanager
def _private_input(fd, name):
    _private(os.stat(name, dir_fd=fd, follow_symlinks=False))
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
        _private(os.fstat(stream.fileno()))
        yield stream


def _read_input(stream):
    data = stream.read(4097)
    _require(len(data) <= 4096)
    return data


def _manifest_contents(fd, name):
    try:
        with _private_input(fd, name) as stream:
            return _read_input(stream)
    except FileNotFoundError:
        return None


def _digests(keys):
    return tuple(hashlib.sha256(key.encode("ascii")).hexdigest() for key in keys)


def _manifest(candidate_id, hashes, info):
    data = {"format": 1, "candidateSha256": candidate_id, "keyHashes": list(hashes),
            "databaseDevice": info.st_dev, "databaseInode": info.st_ino}
    return (json.dumps(data, allow_nan=False) + "\n").encode("ascii")


def _publish_stop(fd, original, marker):
    # Publish the new manifest durably before retiring the ready manifest.
    temporary = ".stop-" + secrets.token_hex(16)
    flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_CREAT | os.O_EXCL
    output = os.open(temporary, flags, 0o600, dir_fd=fd)
    try:
        with os.fdopen(output, "wb") as stream:
            os.fchmod(output, 0o600)
            stream.write(marker)
            stream.flush()
            os.fsync(output)
        _require(_manifest_contents(fd, MANIFEST) == original and _manifest_contents(fd, STOP_MANIFEST) is None)
        os.replace(temporary, STOP_MANIFEST, src_dir_fd=fd, dst_dir_fd=fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError:
            pass


def _state_lock(stream, write):
    fcntl = _locking()
    mode = fcntl.LOCK_EX if write else fcntl.LOCK_SH
    deadline = time.monotonic() + _STATE_LOCK_SECONDS
    while True:
        try:
            fcntl.flock(stream, mode | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise WorkspaceError("The private rehearsal stop state is busy and could not be verified.") from None
            time.sleep(0.01)


def _binding(fd, candidate_id, *, stop=False):
    # Only metadata is needed from SQLite. This also works while a journal is
    # active. Stop writers serialize on the unchanged key file, never the server lock.
    with _private_input(fd, KEYS) as key_file:
        _state_lock(key_file, stop)
        info = os.stat(DATABASE, dir_fd=fd, follow_symlinks=False)
        _private(info)
        _require(info.st_size > 0)
        match = re.fullmatch(rb"([0-9a-f]{48})\n([0-9a-f]{48})\n", _read_input(key_file))
        _require(match and match[1] != match[2])
        keys = (match[1].decode("ascii"), match[2].decode("ascii"))
        original = _manifest(candidate_id, _digests(keys), info)
        marker = (json.dumps({"format": 1, "state": "stopped", "workspaceSha256": hashlib.sha256(original).hexdigest()})
                  + "\n").encode("ascii")
        ready = _manifest_contents(fd, MANIFEST)
        saved_stop = _manifest_contents(fd, STOP_MANIFEST)
        _require(ready is None or ready == original)
        _require(saved_stop is None or saved_stop == marker)
        _require(ready is not None or saved_stop is not None)
        if stop:
            if saved_stop is None:
                _publish_stop(fd, original, marker)
            if ready is not None:
                # This also completes a stop interrupted immediately after rename.
                os.fsync(fd)
                _require(_manifest_contents(fd, MANIFEST) == original)
                os.unlink(MANIFEST, dir_fd=fd)
            os.fsync(fd)
        return keys, stop or saved_stop is not None


def record_stop(directory: Path, candidate: dict) -> None:
    """Durably stop this candidate's workspace, even during its active rehearsal."""
    with _safe_errors(), _directory(directory) as fd:
        _binding(fd, _candidate_id(candidate), stop=True)


def stopped(directory: Path, candidate: dict) -> bool:
    """Read the candidate-bound stop state without opening a database or journal."""
    with _safe_errors(), _directory(directory) as fd:
        return _binding(fd, _candidate_id(candidate))[1]


def _stamp(candidate_id, hashes):
    # The SQLite application_id survives ordinary transactions. It also catches
    # unrelated database bytes written into the original inode.
    return (int(fingerprint([candidate_id, *hashes])[:8], 16) & 0x7fffffff) or 1


@dataclass(frozen=True, repr=False)
class Workspace:
    database: Path
    keys: tuple[str, str]
    _candidate_id: str

    @property
    def key_hashes(self):
        return ",".join(_digests(self.keys))

    @contextmanager
    def lock(self):
        """Keep this lock held for the entire server lifetime."""
        with _exclusive(self.database.parent) as fd:
            with _safe_errors():
                _require(_load(self.database.parent, self._candidate_id, fd) == self)
            yield self


def _load(directory, candidate_id, fd):
    database = directory / DATABASE
    keys, is_stopped = _binding(fd, candidate_id)
    if is_stopped:
        raise WorkspaceError("A stop has been recorded for this private rehearsal workspace.")
    hashes = _digests(keys)
    # A journal left after an interrupted write needs separate recovery. Opening
    # it via the normal record store could change the database during validation.
    for suffix in ("-journal", "-wal", "-shm"):
        _require(not os.path.lexists(directory / (DATABASE + suffix)))
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        _require(db.execute("PRAGMA application_id").fetchone()[0] == _stamp(candidate_id, hashes))
        version = db.execute("PRAGMA user_version").fetchone()[0]
        _require(version == 2)
        record_store.validate_layout(db, version)
        _require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)])
        for table in ("practice", "sync_history", "preferences", "profile_changes"):
            foreign = db.execute(f"SELECT 1 FROM {table} WHERE owner IS NULL OR owner NOT IN (?,?) LIMIT 1", hashes)
            _require(foreign.fetchone() is None)
    return Workspace(database, keys, candidate_id)


def create(directory: Path, candidate: dict) -> Workspace:
    """Initialize an entirely new, owner-only directory for the verified candidate."""
    with _safe_errors():
        candidate_id = _candidate_id(candidate)
        directory = _location(directory)
        if os.name != "posix":
            raise WorkspaceError("Private rehearsal workspace locking requires macOS or Linux.")
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            raise WorkspaceError("A new rehearsal needs a directory that does not exist yet.") from None
        directory.chmod(0o700)
        # Write the manifest last. A partially created directory cannot be resumed.
        with _exclusive(directory) as fd:
            database = directory / DATABASE
            keys = (secrets.token_hex(24), secrets.token_hex(24))
            hashes = _digests(keys)
            _new_file(database, b"")
            with record_store.connection(database) as db:
                db.execute(f"PRAGMA application_id={_stamp(candidate_id, hashes)}")
            _new_file(directory / KEYS, ("\n".join(keys) + "\n").encode("ascii"))
            manifest = _manifest(candidate_id, hashes, database.lstat())
            _new_file(directory / MANIFEST, manifest)
            return _load(directory, candidate_id, fd)


def reopen(directory: Path, candidate: dict) -> Workspace:
    """Verify the same keys and existing database without creating or migrating anything."""
    with _safe_errors():
        candidate_id = _candidate_id(candidate)
        directory = _location(directory)
        with _exclusive(directory) as fd:
            return _load(directory, candidate_id, fd)
