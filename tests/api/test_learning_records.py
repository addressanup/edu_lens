import hashlib
import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.learning_records import router


@pytest.fixture
def record_service(monkeypatch, tmp_path):
    keys = [secrets.token_urlsafe(32) for _ in range(2)]
    monkeypatch.setenv("EDULENS_RECORD_DB", str(tmp_path / "learning.sqlite3"))
    monkeypatch.setenv("EDULENS_RECORD_KEY_HASHES", ",".join(hashlib.sha256(k.encode()).hexdigest() for k in keys))
    def phone():
        app = FastAPI()
        app.include_router(router)
        return TestClient(app, client=("127.0.0.1", 42222))
    return phone, keys, tmp_path


URL = "/api/v1/learning-record/sync"


def send(phone, key, **changes):
    return phone.post(URL, headers={"Authorization": "Bearer " + key}, json=changes)


def report(stamp):
    return dict(started=stamp, seconds=24, questions=4, answers=3, cues=1, guided=True,
                practice="equivalent_fractions", check={"item": 0, "result": "matched", "responded": True},
                attempts=[{"item": 2, "result": "revisit"}, {"item": 0, "result": "matched", "responded": True}])


def test_restore_is_per_learner_and_per_confirmed_save(record_service):
    phone, (first, second), directory = record_service
    old = phone()
    updated = send(old, first, entries=[report(1), report(2)]).json()
    assert [e["started"] for e in updated["entries"]] == [2, 1]
    assert [a["result"] for a in updated["entries"][0]["attempts"]] == ["revisit", "matched"]
    assert send(old, second).json()["entries"] == []
    replacement = phone()
    assert send(replacement, first).json()["entries"] == updated["entries"]
    assert send(replacement, first, flagged=[1]).json()["flagged"] == [1]
    assert send(old, first).json()["flagged"] == [1]
    assert send(replacement, first, removed=[1]).json()["removed"] == [1]
    replay = send(old, first, entries=[report(1), report(2)]).json()
    assert [e["started"] for e in replay["entries"]] == [2] and replay["flagged"] == []
    assert send(old, second).json()["removed"] == []
    db = directory / "learning.sqlite3"
    assert not db.stat().st_mode & 0o077 and first.encode() not in db.read_bytes()


def test_profiles_restore_and_stale_edit_cannot_overwrite(record_service):
    phone, (key, other), _ = record_service
    profile = {"revision": 0, "language": "English", "stage": "High school",
               "goal": "Review later", "support": "Slower speech"}
    assert send(phone(), key, profile=profile).json()["profileAccepted"]
    updated = send(phone(), key, profile={**profile, "stage": "Primary school"}).json()
    assert not updated["profileAccepted"] and updated["profile"]["stage"] == "High school"
    assert send(phone(), other).json()["profile"] is None
    changed = send(phone(), key, profile={**profile, "goal": "Practise on my own", "revision": 1}).json()
    assert changed["profileAccepted"] and changed["profile"]["revision"] == 2


def test_access_schema_retries_and_concurrent_writes(record_service, monkeypatch):
    phone, (key, _), _ = record_service
    assert send(phone(), "incorrect").status_code == 401
    assert phone().post(URL, headers={"Origin": "https://example.org"}, json={}).status_code == 403
    assert send(phone(), key, entries=[{**report(1), "transcript": "private words"}]).status_code == 422
    assert send(phone(), key, entries=[{**report(1), "practice": "arbitrary"}]).status_code == 422
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert all(pool.map(lambda n: send(phone(), key, entries=[report(n)]).is_success, [1, 1, 2, 3]))
    assert [e["started"] for e in send(phone(), key).json()["entries"]] == [3, 2, 1]
    monkeypatch.delenv("EDULENS_RECORD_KEY_HASHES")
    assert send(phone(), key).status_code == 503


def test_incremental_sync_preserves_offline_edits_retries_and_deletions(record_service):
    phone, (key, sibling), _ = record_service
    client = phone()

    def delta(state, **changes):
        reply = client.post(URL, params={"since": state["cursor"], "syncToken": state["syncToken"]},
                            headers={"Authorization": "Bearer " + key}, json=changes)
        reply.raise_for_status()
        return reply.json()

    initial = send(client, key, entries=[report(20), report(30)]).json()
    cursor = initial["cursor"]
    send(client, sibling, entries=[report(100)])
    assert delta(initial)["entries"] == [] and delta(initial)["cursor"] == cursor

    # Another phone changes old reports. An offline upload can have an earlier start time.
    send(client, key, removed=[20], flagged=[30])
    saved = delta(initial, entries=[report(10)])
    assert [row["started"] for row in saved["entries"]] == [30, 10]
    assert saved["flagged"] == [30] and saved["removed"] == [20]
    assert delta(initial, entries=[report(10)]) == saved

    current = saved["cursor"]
    stale = delta(saved, entries=[report(20)], flagged=[30], removed=[20])
    assert stale["cursor"] == current and stale["removed"] == [20] and stale["flagged"] == [30]
    fresh = delta(saved)
    assert fresh["entries"] == fresh["removed"] == fresh["flagged"] == []
    assert delta(saved | {"cursor": current + 100})["entries"] == send(client, key).json()["entries"]


def test_incremental_sync_upgrades_existing_records(record_service):
    phone, (key, _), directory = record_service
    owner = hashlib.sha256(key.encode()).hexdigest()
    with sqlite3.connect(directory / "learning.sqlite3") as db:
        db.execute("CREATE TABLE practice(owner TEXT, started INTEGER, entry TEXT, flagged INTEGER DEFAULT 0,"
                   " PRIMARY KEY(owner, started))")
        db.execute("INSERT INTO practice VALUES(?,1,NULL,0)", (owner,))
        db.execute("INSERT INTO practice VALUES(?,2,?,1)", (owner, '{"started":2}'))
    client = phone()
    restored = send(client, key).json()
    assert restored["entries"] == [{"started": 2}] and restored["flagged"] == [2] and restored["removed"] == [1]
    legacy = client.post(URL, params={"since": restored["cursor"]}, headers={"Authorization": "Bearer " + key}, json={})
    assert legacy.json() == restored
    updated = client.post(URL, params={"since": restored["cursor"], "syncToken": restored["syncToken"]},
                          headers={"Authorization": "Bearer " + key},
                          json={"entries": [report(3)]}).json()
    assert [row["started"] for row in updated["entries"]] == [3]
    assert updated["cursor"] > restored["cursor"] and updated["removed"] == []


@pytest.mark.parametrize("new_writes", [0, 1, 2])
def test_restored_database_replaces_divergent_device_history(record_service, new_writes):
    phone, (key, sibling), directory = record_service
    client = phone()
    def sync_from(snapshot, owner=key, **changes):
        reply = client.post(URL, params={"since": snapshot["cursor"], "syncToken": snapshot["syncToken"]},
                            headers={"Authorization": "Bearer " + owner}, json=changes)
        reply.raise_for_status()
        return reply.json()

    live = directory / "learning.sqlite3"
    backup = directory / "backup.sqlite3"
    def copy_database(source, destination):
        with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)

    common = send(client, key, entries=[report(1), report(2)]).json()
    assert common["fullSnapshot"]
    copy_database(live, backup)
    device = sync_from(common, entries=[report(3)], removed=[1], flagged=[2])
    assert not device["fullSnapshot"] and device["removed"] == [1] and device["flagged"] == [2]
    assert not sync_from(device)["fullSnapshot"]
    copy_database(backup, live)
    for stamp in range(10, 10 + new_writes):
        send(client, key, entries=[report(stamp)])

    # The restored branch can be behind the phone, level with it, or ahead of it.
    assert not sync_from(common)["fullSnapshot"]
    recovered = sync_from(device, entries=[report(20)])
    assert recovered["fullSnapshot"] and recovered["syncToken"] != device["syncToken"]
    assert recovered["removed"] == recovered["flagged"] == []
    assert {entry["started"] for entry in recovered["entries"]} == {1, 2, 20, *range(10, 10 + new_writes)}
    assert sync_from(recovered)["entries"] == []
    retry = sync_from(device, entries=[report(20)])
    assert retry == recovered
    assert sync_from(recovered, owner=sibling)["fullSnapshot"]
