"""Only synthetic records in private temporary directories are used here."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from scripts import rehearsal_workspace as store
from scripts.measure_history import ENDPOINT, create_record_app, report


@pytest.fixture
def candidate():
    return {"rehearsalId": "a" * 32, "model": "local-practice", "accessibility": "standard"}


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "private #1?"


def test_two_independent_records_survive_restart(folder, candidate, monkeypatch, capsys):
    first = store.create(folder, candidate)
    assert {p.name for p in folder.iterdir()} == {store.DATABASE, store.KEYS, store.MANIFEST}
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in folder.iterdir())
    assert tuple((folder / store.KEYS).read_text().splitlines()) == first.keys
    assert first.keys[0] != first.keys[1]
    assert all(re.fullmatch("[0-9a-f]{48}", key) for key in first.keys)
    assert ",".join(hashlib.sha256(k.encode()).hexdigest() for k in first.keys) == first.key_hashes
    assert all(k not in (folder / store.MANIFEST).read_text() and k not in repr(first) for k in first.keys)

    def request(client, key, entries=()):
        result = client.post(ENDPOINT, params={"format": 4}, json={"entries": list(entries)},
                             headers={"Authorization": f"Bearer {key}"})
        assert result.status_code == 200
        return [row["lessonId"] for row in result.json()["entries"]]

    monkeypatch.setenv("EDULENS_RECORD_DB", str(first.database))
    monkeypatch.setenv("EDULENS_RECORD_KEY_HASHES", first.key_hashes)
    for visit in ("first", "return"):
        current = first if visit == "first" else store.reopen(folder, candidate)
        assert current == first
        with current.lock(), TestClient(create_record_app(), client=("127.0.0.1", 3000)) as client:
            for i, key in enumerate(current.keys):
                entry = report(i)
                if visit == "first":
                    assert request(client, key) == []
                    assert request(client, key, [entry]) == [entry["lessonId"]]
                else:
                    assert request(client, key) == [entry["lessonId"]]
    assert capsys.readouterr() == ("", "")


def test_lock_is_exclusive_reusable_and_released_on_error(folder, candidate):
    one = store.create(folder, candidate)
    two = store.reopen(folder, candidate)
    with pytest.raises(RuntimeError, match="caller"), one.lock():
        with pytest.raises(store.WorkspaceError, match="already in use"), two.lock():
            pytest.fail("Acquired a competing launch lock")
        with pytest.raises(store.WorkspaceError, match="already in use"):
            store.reopen(folder, candidate)
        raise RuntimeError("caller")
    with two.lock():
        pass


def test_lock_blocks_other_processes_during_launch(folder, candidate):
    ws = store.create(folder, candidate)
    contender = """
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_DIRECTORY | os.O_RDONLY)
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit(1)
finally:
    os.close(fd)
"""
    command = [sys.executable, "-I", "-c", contender, str(folder)]
    with ws.lock():
        blocked = subprocess.run(command, capture_output=True, timeout=10, check=False)
    assert (blocked.returncode, blocked.stdout, blocked.stderr) == (1, b"", b"")
    subprocess.run(command, capture_output=True, timeout=10, check=True)


@pytest.mark.parametrize("change", [{"model": "live"}, {"rehearsalId": None}, {"accessibility": "changed"}])
def test_binds_entire_packet(folder, candidate, change):
    store.create(folder, candidate)
    with pytest.raises(store.WorkspaceError):
        store.reopen(folder, candidate | change)


def test_invalid_candidate_never_creates_files(folder, candidate):
    with pytest.raises(store.WorkspaceError):
        store.create(folder, candidate | {"model": "live"})
    assert not folder.exists()


def test_create_refuses_preexisting_directory_and_database(folder, candidate):
    folder.mkdir()
    with pytest.raises(store.WorkspaceError):
        store.create(folder, candidate)
    sentinel = folder / store.DATABASE
    sentinel.write_bytes(b"synthetic sentinel")
    with pytest.raises(store.WorkspaceError):
        store.create(folder, candidate)
    assert list(folder.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b"synthetic sentinel"


def test_interrupted_creation_cannot_be_resumed(folder, candidate, monkeypatch):
    def stop(_database):
        raise sqlite3.DatabaseError("synthetic private diagnostic")

    monkeypatch.setattr(store.record_store, "connection", stop)
    with pytest.raises(store.WorkspaceError) as error:
        store.create(folder, candidate)
    assert "private diagnostic" not in str(error.value)
    assert not (folder / store.MANIFEST).exists()
    with pytest.raises(store.WorkspaceError):
        store.reopen(folder, candidate)
    with pytest.raises(store.WorkspaceError):
        store.create(folder, candidate)


@pytest.mark.parametrize("filename", [store.DATABASE, store.KEYS, store.MANIFEST])
def test_missing_files_are_never_created_on_return(folder, candidate, filename, monkeypatch):
    old = store.create(folder, candidate)
    missing = folder / filename
    missing.unlink()
    monkeypatch.setattr(store.record_store, "connection", lambda *_: pytest.fail("Opened a mutating connection"))
    with pytest.raises(store.WorkspaceError):
        store.reopen(folder, candidate)
    with pytest.raises(store.WorkspaceError), old.lock():
        pytest.fail("Launched after losing workspace identity")
    assert not missing.exists()


@pytest.mark.parametrize("filename", [store.DATABASE, store.KEYS, store.MANIFEST])
def test_linked_private_files_are_rejected(folder, candidate, filename, tmp_path):
    store.create(folder, candidate)
    target = folder / filename
    moved = tmp_path / "elsewhere"
    target.rename(moved)
    target.symlink_to(moved)
    with pytest.raises(store.WorkspaceError):
        store.reopen(folder, candidate)
    target.unlink()
    os.link(moved, target)
    with pytest.raises(store.WorkspaceError):
        store.reopen(folder, candidate)


def test_directory_symlinks_and_symlinked_ancestors_are_rejected(tmp_path, folder, candidate):
    store.create(folder, candidate)
    alias = tmp_path / "alias"
    alias.symlink_to(folder, target_is_directory=True)
    with pytest.raises(store.WorkspaceError):
        store.reopen(alias, candidate)
    with pytest.raises(store.WorkspaceError):
        store.create(alias / "new", candidate)
    assert not (folder / "new").exists()


@pytest.mark.parametrize("name", [".", store.DATABASE, store.KEYS, store.MANIFEST])
def test_permissions_must_remain_private(folder, candidate, name):
    store.create(folder, candidate)
    (folder / name).chmod(0o750 if name == "." else 0o640)
    with pytest.raises(store.WorkspaceError):
        store.reopen(folder, candidate)


@pytest.mark.parametrize("changes", ["order", "duplicated", "edited", "extra", "oversized"])
def test_key_changes_hold_without_exposing_values(folder, candidate, changes):
    ws = store.create(folder, candidate)
    a, b = ws.keys
    contents = {"order": [b, a], "duplicated": [a, a], "edited": ["c" * 48, b],
                "extra": [a, b, a], "oversized": ["a" * 5000]}
    (folder / store.KEYS).write_text("\n".join(contents[changes]) + "\n")
    with pytest.raises(store.WorkspaceError) as failure:
        store.reopen(folder, candidate)
    assert all(text not in str(failure.value) for text in [a, b, str(folder)])


def test_copied_database_cannot_replace_original_even_if_byte_identical(folder, candidate, tmp_path):
    ws = store.create(folder, candidate)
    duplicate = tmp_path / "copy"
    shutil.copy2(ws.database, duplicate)
    duplicate.replace(ws.database)
    with pytest.raises(store.WorkspaceError):
        store.reopen(folder, candidate)


def test_another_workspace_database_written_into_same_inode_is_refused(folder, candidate, tmp_path):
    ws = store.create(folder, candidate)
    other = store.create(tmp_path / "other", candidate)
    before = ws.database.stat().st_ino
    ws.database.write_bytes(other.database.read_bytes())
    assert ws.database.stat().st_ino == before
    with pytest.raises(store.WorkspaceError):
        store.reopen(folder, candidate)


@pytest.mark.parametrize("sql", [
    "PRAGMA user_version=0", "DROP TABLE practice",
    "INSERT INTO sync_history VALUES ('unknown-owner', 0, 'synthetic')",
])
def test_wrong_schema_or_unrecognized_owner_remains_untouched(folder, candidate, sql):
    ws = store.create(folder, candidate)
    with closing(sqlite3.connect(ws.database)) as db:
        db.execute(sql)
        db.commit()
    prior = ws.database.read_bytes()
    with pytest.raises(store.WorkspaceError):
        store.reopen(folder, candidate)
    assert ws.database.read_bytes() == prior


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_unexpected_sqlite_sidecars_even_dangling_links_hold(folder, candidate, suffix):
    ws = store.create(folder, candidate)
    sidecar = folder / (ws.database.name + suffix)
    sidecar.symlink_to(folder / "absent")
    with pytest.raises(store.WorkspaceError):
        store.reopen(folder, candidate)
    assert sidecar.is_symlink()


def test_wrong_manifest_and_unreadable_private_data_are_sanitized(folder, candidate):
    store.create(folder, candidate)
    manifest = folder / store.MANIFEST
    saved = json.loads(manifest.read_bytes())
    original = manifest.read_bytes()
    for content in (b"private non-JSON text", b"\xff", json.dumps(saved | {"format": True}).encode(),
                    b'{"format": 0, ' + original[1:], original.replace(b'"format": 1', b'"format": NaN')):
        manifest.write_bytes(content)
        with pytest.raises(store.WorkspaceError, match="could not be verified"):
            store.reopen(folder, candidate)


def test_stop_during_an_active_transaction_never_opens_the_database_or_journal(folder, candidate, monkeypatch, capsys):
    candidate = candidate | {"operatorNote": "private synthetic observer note"}
    ws = store.create(folder, candidate)
    original = (folder / store.MANIFEST).read_bytes()
    with ws.lock(), closing(sqlite3.connect(ws.database)) as active:
        active.execute("BEGIN EXCLUSIVE")
        active.execute("CREATE TABLE deliberately_uncommitted (value TEXT)")
        with monkeypatch.context() as guarded:
            open_file = os.open

            def check_open(name, *args, **kwargs):
                assert not os.fspath(name).startswith(store.DATABASE)
                return open_file(name, *args, **kwargs)

            guarded.setattr(store.os, "open", check_open)
            guarded.setattr(store.sqlite3, "connect", lambda *a, **kw: pytest.fail("Opened SQLite"))
            guarded.setattr(store, "_exclusive", lambda *a: pytest.fail("Used the server lock"))
            assert store.stopped(folder, candidate) is False
            store.record_stop(folder, candidate)
            assert store.stopped(folder, candidate) is True
        active.rollback()
    marker = folder / store.STOP_MANIFEST
    assert json.loads(marker.read_bytes()) == {
        "format": 1, "state": "stopped", "workspaceSha256": hashlib.sha256(original).hexdigest()}
    assert stat.S_IMODE(marker.stat().st_mode) == 0o600 and not (folder / store.MANIFEST).exists()
    for private in (*ws.keys, *ws.key_hashes.split(","), str(folder), candidate["operatorNote"]):
        assert private not in marker.read_text()
    with pytest.raises(store.WorkspaceError, match="stop has been recorded"):
        store.reopen(folder, candidate)
    with pytest.raises(store.WorkspaceError, match="stop has been recorded"), ws.lock():
        pytest.fail("Acquired the server lock for a stopped workspace")
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("already_stopped", [False, True])
def test_stop_and_poll_reject_a_different_candidate_without_modifying_either_manifest(folder, candidate, already_stopped):
    store.create(folder, candidate)
    if already_stopped:
        store.record_stop(folder, candidate)
    before = {p.name: (p.stat().st_ino, p.stat().st_mtime_ns) for p in folder.iterdir()}
    for operation in (store.stopped, store.record_stop):
        with pytest.raises(store.WorkspaceError, match="could not be verified"):
            operation(folder, candidate | {"accessibility": "different"})
    for _ in range(3):
        assert store.stopped(folder, candidate) is already_stopped
    assert before == {p.name: (p.stat().st_ino, p.stat().st_mtime_ns) for p in folder.iterdir()}


def test_restoring_the_old_ready_manifest_cannot_reopen_a_stopped_workspace(folder, candidate):
    ws = store.create(folder, candidate)
    ready = folder / store.MANIFEST
    before = ready.read_bytes()
    store.record_stop(folder, candidate)
    ready.write_bytes(before)
    ready.chmod(0o600)
    assert store.stopped(folder, candidate)
    with pytest.raises(store.WorkspaceError, match="stop has been recorded"), ws.lock():
        pytest.fail("Restarted a stopped workspace")
    store.record_stop(folder, candidate)
    assert not ready.exists() and store.stopped(folder, candidate)


@pytest.mark.parametrize("damage", ["missing", "symlink", "hardlink", "other-workspace", "public", "malformed"])
def test_missing_relocated_or_tampered_stop_fails_closed(folder, candidate, tmp_path, damage):
    ws = store.create(folder, candidate)
    store.record_stop(folder, candidate)
    marker = folder / store.STOP_MANIFEST
    if damage == "missing":
        marker.unlink()
    elif damage in ("symlink", "hardlink"):
        outside = tmp_path / "outside.json"
        marker.rename(outside)
        if damage == "hardlink":
            os.link(outside, marker)
        else:
            marker.symlink_to(outside)
    elif damage == "other-workspace":
        other = tmp_path / "other"
        store.create(other, candidate)
        store.record_stop(other, candidate)
        marker.write_bytes((other / store.STOP_MANIFEST).read_bytes())
    elif damage == "public":
        marker.chmod(0o640)
    else:
        marker.write_text("private invalid contents")
    for operation in (store.stopped, store.reopen, store.record_stop):
        with pytest.raises(store.WorkspaceError, match="could not be verified"):
            operation(folder, candidate)
    with pytest.raises(store.WorkspaceError), ws.lock():
        pytest.fail("Reopened a damaged stopped workspace")
    assert not (folder / store.MANIFEST).exists()


@pytest.mark.parametrize("point", ["file-sync", "publish", "marker-dir-sync", "retire", "final-sync"])
def test_interrupted_stop_preserves_a_verifiable_state_and_is_retryable(folder, candidate, monkeypatch, point):
    store.create(folder, candidate)
    fsync, replace, unlink = os.fsync, os.replace, os.unlink
    syncs = []

    def sync(fd):
        kind = "file" if stat.S_ISREG(os.fstat(fd).st_mode) else "directory"
        syncs.append(kind)
        failure = {"file-sync": ["file"], "marker-dir-sync": ["file", "directory"],
                   "final-sync": ["file", "directory", "directory"]}.get(point)
        if syncs == failure:
            raise OSError("private io diagnostic")
        fsync(fd)

    def publish(src, dst, **kwargs):
        if point == "publish" and dst == store.STOP_MANIFEST:
            raise OSError("private io diagnostic")
        replace(src, dst, **kwargs)

    def retire(path, **kwargs):
        if point == "retire" and path == store.MANIFEST:
            raise OSError("private io diagnostic")
        unlink(path, **kwargs)

    with monkeypatch.context() as broken:
        broken.setattr(os, "fsync", sync)
        broken.setattr(os, "replace", publish)
        broken.setattr(os, "unlink", retire)
        with pytest.raises(store.WorkspaceError, match="could not be verified") as failure:
            store.record_stop(folder, candidate)
    assert "private io diagnostic" not in str(failure.value)
    assert store.stopped(folder, candidate) == (point in ("marker-dir-sync", "retire", "final-sync"))
    assert not list(folder.glob(".stop-*"))
    store.record_stop(folder, candidate)
    assert store.stopped(folder, candidate) and not (folder / store.MANIFEST).exists()


@pytest.mark.parametrize("replaced", [store.MANIFEST, store.STOP_MANIFEST])
def test_stop_publication_leaves_a_substituted_manifest_untouched(folder, candidate, monkeypatch, replaced):
    store.create(folder, candidate)
    fsync = os.fsync
    path = folder / replaced

    def substitute(fd):
        fsync(fd)
        if stat.S_ISREG(os.fstat(fd).st_mode):
            path.write_bytes(b"unrelated private manifest")
            path.chmod(0o600)

    monkeypatch.setattr(os, "fsync", substitute)
    with pytest.raises(store.WorkspaceError, match="could not be verified"):
        store.record_stop(folder, candidate)
    assert path.read_bytes() == b"unrelated private manifest"
    assert (folder / store.MANIFEST).exists() and not list(folder.glob(".stop-*"))
    with pytest.raises(store.WorkspaceError):
        store.stopped(folder, candidate)


def test_concurrent_stop_and_poll_are_idempotent_and_cannot_return_to_ready(folder, candidate):
    ws = store.create(folder, candidate)
    start = threading.Barrier(6)
    committed = threading.Event()

    def worker(index):
        start.wait(timeout=5)
        if index < 3:
            store.record_stop(folder, candidate)
            committed.set()
        else:
            seen = False
            for _ in range(12):
                already_committed = committed.is_set()
                value = store.stopped(folder, candidate)
                assert value or not (seen or already_committed)
                seen = value

    with ws.lock(), ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(worker, range(6)))
    marker = folder / store.STOP_MANIFEST
    before = marker.stat()
    store.record_stop(folder, candidate)
    assert os.path.samestat(before, marker.stat()) and before.st_mtime_ns == marker.stat().st_mtime_ns
    assert committed.is_set() and store.stopped(folder, candidate)


def test_foreign_lock_has_a_bounded_wait_and_leaves_ready_state_untouched(folder, candidate, monkeypatch):
    store.create(folder, candidate)
    monkeypatch.setattr(store, "_STATE_LOCK_SECONDS", 0.03)
    holder = """import fcntl, sys
with open(sys.argv[1], 'rb') as stream:
    fcntl.flock(stream, fcntl.LOCK_EX)
    print('ready', flush=True)
    sys.stdin.buffer.read(1)
"""
    with subprocess.Popen([sys.executable, "-I", "-c", holder, str(folder / store.KEYS)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            assert process.stdout.readline() == b"ready\n"
            for operation in (store.stopped, store.record_stop):
                with pytest.raises(store.WorkspaceError, match="state is busy"):
                    operation(folder, candidate)
        finally:
            process.communicate(input=b"x", timeout=5)
    assert not store.stopped(folder, candidate)
