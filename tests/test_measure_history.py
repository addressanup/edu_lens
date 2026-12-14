import hashlib
import secrets
import sqlite3
from contextlib import closing, contextmanager
from threading import Event

import pytest
from fastapi.testclient import TestClient

from scripts import measure_history
from src.api import record_store


def _coordinate_in_process_trial(monkeypatch):
    # Releasing both HTTP callers together doesn't guarantee that the fast
    # in-process restore will see the writer. Wait for SQLite on the server
    # connection, never for the benchmark's own lock-holding connection.
    restore = measure_history.contended_restore
    sync = measure_history.sync
    connection = record_store.connection

    def coordinated(*args, **kwargs):
        writing = Event()

        def trace(statement):
            if statement == "BEGIN IMMEDIATE":
                writing.set()

        @contextmanager
        def observe(path):
            with connection(path) as db:
                db.set_trace_callback(trace)
                yield db

        def ordered_sync(client, state=None, **changes):
            if state is None:  # Only the full restore, not the initial delta or the writer.
                assert writing.wait(timeout=3), "Competing write never reached SQLite"
            return sync(client, state, **changes)

        with monkeypatch.context() as patch:
            patch.setattr(record_store, "connection", observe)
            patch.setattr(measure_history, "sync", ordered_sync)
            return restore(*args, **kwargs)

    monkeypatch.setattr(measure_history, "contended_restore", coordinated)


@pytest.mark.parametrize("record_format", [3, 4])
def test_history_trial_runs_recovery_against_temporary_store(monkeypatch, tmp_path, record_format):
    configured = tmp_path / "configured.sqlite3"
    configured.write_bytes(b"untouched")
    monkeypatch.setenv("EDULENS_RECORD_DB", str(configured))

    # Exercise the real write-lock failure without waiting five seconds in the fast gate.
    connect = sqlite3.connect

    def brief_timeout(*args, **kwargs):
        return connect(*args, **(kwargs | {"timeout": 0.025}))

    verify_retry = measure_history.verify_retry

    def brief_lock_rehearsal(*args, **kwargs):
        with monkeypatch.context() as patch:
            patch.setattr(sqlite3, "connect", brief_timeout)
            return verify_retry(*args, **kwargs)

    monkeypatch.setattr(measure_history, "verify_retry", brief_lock_rehearsal)
    _coordinate_in_process_trial(monkeypatch)

    @contextmanager
    def in_process(db, key, version):
        assert db != configured
        with monkeypatch.context() as env:
            env.setenv("EDULENS_RECORD_DB", str(db))
            env.setenv("EDULENS_RECORD_KEY_HASHES", hashlib.sha256(key.encode()).hexdigest())
            app = measure_history.create_record_app()
            with TestClient(app, client=("127.0.0.1", 40000), headers={"Authorization": "Bearer " + key}) as client:
                client.params = {"format": version}
                yield client

    monkeypatch.setattr(measure_history, "record_service", in_process)
    trial = measure_history.measure(102, 2, record_format)  # Cross the 100-entry upload limit and include timestamp collisions.
    assert configured.read_bytes() == b"untouched"
    assert trial["verifiedRetryAndIntegrityTrials"] == 2
    assert trial["verifiedConcurrentTrials"] == 2
    operations = trial["operations"]
    assert operations["coldRestore"]["bodyBytes"]["min"] > operations["singleFlag"]["bodyBytes"]["max"]
    assert operations["singleFlag"]["bodyBytes"]["min"] > operations["unchanged"]["bodyBytes"]["max"]
    assert trial["lockedWrite503Ms"] > 0
    assert {"reserveMs", "commitMs"} <= operations["waitingFlag"].keys()
    assert operations["waitingFlag"]["overlapMs"]["min"] > 0
    assert {"reserveMs", "commitMs"} <= operations["singleFlag"].keys()
    assert "reserveMs" not in operations["concurrentRestore"]
    assert operations["waitingFlag"]["bodyBytes"]["max"] < operations["concurrentRestore"]["bodyBytes"]["min"]
    for sample in operations.values():
        assert sample["decodeReadyMs"]["median"] >= sample["receiveMs"]["median"] > 0
        for values in sample.values():
            assert values["min"] <= values["median"] <= values["max"]


def test_serial_flag_after_release_cannot_qualify_as_a_concurrent_trial(tmp_path, monkeypatch):
    db = tmp_path / "trial.sqlite3"
    first = measure_history.report(0)
    released = Event()
    sync = measure_history.sync

    @contextmanager
    def release_holder(connection):
        with closing(connection):
            yield connection
        released.set()

    def delayed_flag(*args, **kwargs):
        if kwargs.get("reservation_window"):
            assert released.wait(timeout=5)
        return sync(*args, **kwargs)

    with measure_history.record_service(db, secrets.token_urlsafe(32), 4) as client:
        saved, _ = sync(client, entries=[first])
        state, _ = sync(client, saved, flagged=[first["lessonId"]])
        sync(client, state, entries=[measure_history.report(1)])
        monkeypatch.setattr(measure_history, "closing", release_holder)
        monkeypatch.setattr(measure_history, "sync", delayed_flag)
        with pytest.raises(RuntimeError, match="did not overlap"):
            measure_history.contended_restore(client, db, state, [first], first["lessonId"])


def test_duplicate_ids_in_a_full_restore_are_detected_even_when_count_matches():
    first, second = (measure_history.report(index) for index in range(2))
    assert first["started"] == second["started"] and first["lessonId"] != second["lessonId"]
    duplicate = {"format": 3, "fullSnapshot": True, "entries": [first, first]}
    with pytest.raises(RuntimeError, match="IDs"):
        measure_history.verify(duplicate, [first, second], full=True)


@pytest.mark.parametrize("size,repeats", [(0, 1), (5, 0)])
def test_invalid_measurement_does_not_open_a_database(size, repeats):
    with pytest.raises(ValueError, match="positive"):
        measure_history.measure(size, repeats)


def test_service_overrides_configured_credentials_and_uses_loopback(monkeypatch, tmp_path):
    monkeypatch.setenv("EDULENS_RECORD_DB", "/configured.sqlite3")
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated")
    key = "fictional-opaque-test-key"
    database = tmp_path / "synthetic.sqlite3"

    @contextmanager
    def capture(**settings):
        assert settings["application"] == "scripts.measure_history:create_record_app"
        assert settings["EDULENS_RECORD_DB"] == str(database)
        assert settings["EDULENS_RECORD_KEY_HASHES"] == hashlib.sha256(key.encode()).hexdigest()
        assert settings["PYTHON_DOTENV_DISABLED"] == "1"
        assert settings["OPENAI_API_KEY"] == settings["EDULENS_REALTIME_MODEL"] == ""
        yield "127.0.0.1:40001"

    monkeypatch.setattr(measure_history, "local_server", capture)
    with measure_history.record_service(database, key, 4) as client:
        assert client.params["format"] == "4"
        assert client.base_url.host == "127.0.0.1"
        assert client.headers["Authorization"] == f"Bearer {key}"
        assert client.headers["Accept-Encoding"] == "identity"
