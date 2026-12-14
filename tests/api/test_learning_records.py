import hashlib
import json
import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from uuid import uuid4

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
    return {"started": stamp, "seconds": 24, "questions": 4, "answers": 3, "cues": 1, "guided": True,
            "practice": "equivalent_fractions", "check": {"item": 0, "result": "matched", "responded": True},
            "attempts": [{"item": 2, "result": "revisit"}, {"item": 0, "result": "matched", "responded": True}]}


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
    assert send_modern(replacement, first, **observed_removal(replacement, first, "legacy-1")).json()["reviewDeleted"] == ["legacy-1"]
    replay = send_modern(old, first, entries=[legacy_report(1), legacy_report(2)]).json()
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
    tokenless = send(phone(), key, entries=[report(1)], profile={**profile, "goal": "Practise on my own", "revision": 1}).json()
    assert not tokenless["profileAccepted"] and "Update the companion" in tokenless["profileIssue"]
    assert len(tokenless["entries"]) == 1 and tokenless["profile"] == updated["profile"]
    changed = send(phone(), key, profile={**updated["profile"], "goal": "Practise on my own"}).json()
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


def test_reader_blocks_commit_without_partially_saving_a_write(record_service, monkeypatch):
    phone, (key, _), directory = record_service
    client = phone()
    first = send_modern(client, key, entries=[legacy_report(1)])
    assert "server-timing" not in first.headers and "x-benchmark-reservation-ns" not in first.headers
    first.raise_for_status()
    before = first.json()

    with closing(sqlite3.connect(directory / "learning.sqlite3")) as reader, monkeypatch.context() as short_timeout:
        reader.execute("BEGIN")
        assert reader.execute("SELECT COUNT(*) FROM practice").fetchone() == (1,)
        connect = sqlite3.connect
        short_timeout.setattr(sqlite3, "connect", lambda *args, **kwargs: connect(*args, **(kwargs | {"timeout": 0.02})))
        failed = send_modern(client, key, before, entries=[legacy_report(2)], flagged=["legacy-1"])
        assert failed.status_code == 503 and "server-timing" not in failed.headers

    assert send_modern(client, key).json() == before
    saved = send_modern(client, key, before, entries=[legacy_report(2)], flagged=["legacy-1"]).json()
    assert saved["cursor"] == before["cursor"] + 1 and saved["flagged"] == ["legacy-1"]
    assert [entry["lessonId"] for entry in saved["entries"]] == ["legacy-2", "legacy-1"]


def test_incremental_sync_preserves_offline_edits_retries_and_deletions(record_service):
    phone, (key, sibling), _ = record_service
    client = phone()

    def delta(state, **changes):
        reply = send_modern(client, key, state, **changes)
        reply.raise_for_status()
        return reply.json()

    initial = send(client, key, entries=[report(20), report(30)]).json()
    cursor = initial["cursor"]
    send(client, sibling, entries=[report(100)])
    assert delta(initial)["entries"] == [] and delta(initial)["cursor"] == cursor

    # Another phone changes old reports. An offline upload can have an earlier start time.
    send_modern(client, key, flagged=["legacy-30"], **observed_removal(client, key, "legacy-20")).raise_for_status()
    saved = delta(initial, entries=[legacy_report(10)])
    assert [row["started"] for row in saved["entries"]] == [30, 10]
    assert saved["flagged"] == ["legacy-30"] and saved["reviewDeleted"] == ["legacy-20"]
    assert delta(initial, entries=[legacy_report(10)]) == saved

    current = saved["cursor"]
    stale = delta(saved, entries=[legacy_report(20)], flagged=["legacy-30"], removed=["legacy-20"])
    assert stale["cursor"] == current and stale["reviewDeleted"] == ["legacy-20"] and stale["flagged"] == ["legacy-30"]
    fresh = delta(saved)
    assert fresh["entries"] == fresh["removed"] == fresh["flagged"] == []
    assert delta(saved | {"cursor": current + 100})["entries"] == send_modern(client, key).json()["entries"]


def test_incremental_sync_upgrades_existing_records(record_service):
    phone, (key, _), directory = record_service
    owner = hashlib.sha256(key.encode()).hexdigest()
    with sqlite3.connect(directory / "learning.sqlite3") as db:
        db.execute("CREATE TABLE practice(owner TEXT, started INTEGER, entry TEXT, flagged INTEGER DEFAULT 0,"
                   " PRIMARY KEY(owner, started))")
        db.execute("INSERT INTO practice VALUES(?,1,NULL,0)", (owner,))
        db.execute("INSERT INTO practice VALUES(?,2,?,1)", (owner, '{"started":2}'))
    client = phone()
    restored = send_modern(client, key).json()
    assert restored["entries"] == [{"started": 2, "lessonId": "legacy-2"}]
    assert restored["flagged"] == ["legacy-2"] and restored["reviewDeleted"] == ["legacy-1"]
    legacy = client.post(URL, params={"since": restored["cursor"]}, headers={"Authorization": "Bearer " + key}, json={})
    assert legacy.status_code == 409 and legacy.json()["code"] == "upgrade_required"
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
        reply = send_modern(client, owner, snapshot, **changes)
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
    device = sync_from(common, entries=[legacy_report(3)], flagged=["legacy-2"], **observed_removal(client, key, "legacy-1"))
    assert not device["fullSnapshot"] and device["reviewDeleted"] == ["legacy-1"] and device["flagged"] == ["legacy-2"]
    assert not sync_from(device)["fullSnapshot"]
    copy_database(backup, live)
    for stamp in range(10, 10 + new_writes):
        send(client, key, entries=[report(stamp)])

    # The restored branch can be behind the phone, level with it, or ahead of it.
    assert not sync_from(common)["fullSnapshot"]
    recovered = sync_from(device, entries=[legacy_report(20)])
    assert recovered["fullSnapshot"] and recovered["syncToken"] != device["syncToken"]
    assert recovered["removed"] == recovered["flagged"] == []
    assert {entry["started"] for entry in recovered["entries"]} == {1, 2, 20, *range(10, 10 + new_writes)}
    assert sync_from(recovered)["entries"] == []
    retry = sync_from(device, entries=[legacy_report(20)])
    assert retry == recovered
    assert sync_from(recovered, owner=sibling)["fullSnapshot"]


def legacy_report(stamp):
    return report(stamp) | {"lessonId": f"legacy-{stamp}"}


def send_modern(client, key, state=None, record_format=4, **changes):
    params = {"format": record_format}
    if state:
        params.update(since=state["cursor"], syncToken=state["syncToken"])
    return client.post(URL, params=params, headers={"Authorization": "Bearer " + key}, json=changes)


def observed_removal(client, key, lesson_id):
    """Simulate selecting a specific live server report, then confirming its deletion."""
    restored = send_modern(client, key).json()
    return {"removed": [lesson_id], "legacyDeleteTokens": {lesson_id: restored["legacyDeleteTokens"][lesson_id]}}


def test_report_ids_allow_independent_same_time_reports_and_prevent_legacy_corruption(record_service):
    phone, (key, other), _ = record_service
    client = phone()
    original = report(1700000000000)
    first_id, second_id = str(uuid4()), str(uuid4())
    first = original | {"lessonId": first_id, "displayed": 3, "heard": 2, "source": "phone_stand"}
    second = original | {"lessonId": second_id}
    saved = send_modern(client, key, entries=[first, second]).json()
    assert saved["format"] == 4
    assert {e["lessonId"] for e in saved["entries"]} == {first_id, second_id}
    replay = send_modern(client, key, saved, entries=[first]).json()
    assert replay["cursor"] == saved["cursor"]
    assert len(replay["entries"]) == 1 and replay["entries"][0]["displayed"] == 3 and replay["entries"][0]["heard"] == 2
    assert send_modern(client, key, entries=[first | {"seconds": 250}]).status_code == 409
    assert send(client, key, removed=[original["started"]]).status_code == 409
    assert send(client, key).status_code == 409
    assert send_modern(client, other).json()["entries"] == []
    edited = send_modern(client, key, saved, flagged=[first_id], removed=[second_id]).json()
    assert edited["flagged"] == [first_id] and edited["removed"] == [second_id]
    restore = send_modern(client, key, entries=[second]).json()
    assert [e["lessonId"] for e in restore["entries"]] == [first_id]
    assert restore["removed"] == [second_id]
    assert send_modern(client, key, removed=[original["started"]]).status_code == 422
    assert send(client, key, removed=[first_id]).status_code == 422


def test_early_uuid_deletion_suppresses_late_offline_report(record_service):
    phone, (key, _), _ = record_service
    client = phone()
    lesson_id = str(uuid4())
    deleted = send_modern(client, key, removed=[lesson_id]).json()
    assert deleted["removed"] == [lesson_id]
    assert send(client, key).json()["removed"] == []
    replay = send_modern(client, key, deleted, entries=[report(101) | {"lessonId": lesson_id}]).json()
    assert replay["removed"] == [lesson_id] and not replay["entries"]
    assert send(client, key).json()["code"] == "upgrade_required"


def test_legacy_id_migration_and_repeated_old_client_upload(record_service):
    phone, (key, _), _ = record_service
    client = phone()
    legacy = send(client, key, entries=[report(100), report(101)], flagged=[100]).json()
    assert "lessonId" not in legacy["entries"][0]
    modern = send_modern(client, key, **observed_removal(client, key, "legacy-101")).json()
    assert modern["entries"][0]["lessonId"] == "legacy-100"
    assert modern["reviewDeleted"] == ["legacy-101"] and modern["flagged"] == ["legacy-100"]
    assert send_modern(client, key, modern, entries=modern["entries"]).json()["cursor"] == modern["cursor"]
    assert send_modern(client, key, entries=[report(100) | {"lessonId": "legacy-90"}]).status_code == 422
    assert send(client, key, entries=[report(100) | {"seconds": 1234}]).status_code == 409
    assert send_modern(client, key, **observed_removal(client, key, "legacy-100")).json()["reviewDeleted"] == ["legacy-101", "legacy-100"]
    assert send(client, key, entries=[report(100)]).json()["code"] == "upgrade_required"


def test_migrated_timestamp_boundaries_apply_to_entries_flags_and_removals(record_service):
    phone, (key, _), _ = record_service
    client = phone()
    last = 2**53 - 1
    entry = legacy_report(last)
    saved = send_modern(client, key, entries=[entry], flagged=[entry["lessonId"]]).json()
    assert saved["flagged"] == [entry["lessonId"]]
    for invalid in ("legacy-0", "legacy-01", f"legacy-{last + 1}"):
        for changes in ({"entries": [entry | {"lessonId": invalid}]}, {"flagged": [invalid]}, {"removed": [invalid]}):
            assert send_modern(client, key, **changes).status_code == 422
    assert send_modern(client, key).json() == saved
    removed = send_modern(client, key, **observed_removal(client, key, entry["lessonId"])).json()
    assert removed["reviewDeleted"] == [entry["lessonId"]] and not removed["entries"]


def test_legacy_projection_can_flag_modern_report_without_changing_counts(record_service):
    phone, (key, _), _ = record_service
    client = phone()
    entry = report(12345) | {"lessonId": str(uuid4()), "displayed": 4, "heard": 2}
    send_modern(client, key, entries=[entry]).raise_for_status()
    legacy = send(client, key).json()
    assert legacy["entries"][0]["lessonId"] == entry["lessonId"]
    assert legacy["entries"][0]["heard"] == 2
    for action in ("removed", "flagged"):
        unproven = send(client, key, **{action: [12345]})
        assert unproven.status_code == 409 and set(unproven.json()) == {"detail"}
        assert send(client, key, entries=[report(12345)], **{action: [12345]}).status_code == 409
    unchanged = send_modern(client, key).json()
    assert len(unchanged["entries"]) == 1 and unchanged["flagged"] == unchanged["removed"] == []
    assert send(client, key, entries=legacy["entries"], flagged=[12345]).json()["flagged"] == [12345]
    saved = send_modern(client, key).json()
    assert saved["flagged"] == [entry["lessonId"]]
    assert saved["entries"][0]["heard"] == 2 and saved["entries"][0]["displayed"] == 4
    assert send(client, key, entries=legacy["entries"], removed=[12345]).json()["code"] == "upgrade_required"


def test_pref_version_tokens_survive_restore_and_retries(record_service):
    phone, (key, _), directory = record_service
    client = phone()
    profile = {"revision": 0, "language": "English", "stage": "High school",
               "goal": "Review later", "support": "Slower speech", "mutationId": str(uuid4())}
    base = send_modern(client, key, profile=profile).json()["profile"]
    assert send_modern(client, key, profile=profile).json()["profile"] == base
    path, backup = directory / "learning.sqlite3", directory / "backup.sqlite3"
    def copy_database(src, dst):
        with closing(sqlite3.connect(src)) as source, closing(sqlite3.connect(dst)) as target:
            source.backup(target)
    copy_database(path, backup)
    stale = send_modern(client, key, profile=base | {"goal": "Practise on my own", "mutationId": str(uuid4())}).json()["profile"]
    copy_database(backup, path)
    change = base | {"stage": "Middle school", "mutationId": str(uuid4())}
    current = send_modern(client, key, profile=change).json()["profile"]
    assert current["revision"] == stale["revision"] and current["versionToken"] != stale["versionToken"]
    conflict = send_modern(client, key, entries=[report(205) | {"lessonId": str(uuid4())}],
                           profile=stale | {"support": "Spoken only", "mutationId": str(uuid4())}).json()
    assert not conflict["profileAccepted"] and conflict["profile"] == current and len(conflict["entries"]) == 1
    newer = send_modern(client, key, profile=current | {"support": "Spoken only", "mutationId": str(uuid4())}).json()["profile"]
    acknowledged = send_modern(client, key, profile=change).json()
    assert acknowledged["profileAccepted"] and acknowledged["profile"] == newer
    reused = send_modern(client, key, profile=change | {"goal": "Understand the example"}).json()
    assert not reused["profileAccepted"] and reused["profile"] == newer


def test_migrated_timestamp_only_deletion_never_erases_an_independent_uuid(record_service):
    phone, (key, _), _ = record_service
    client = phone()
    stamp = 304
    first, second = str(uuid4()), str(uuid4())
    send_modern(client, key, entries=[report(stamp) | {"lessonId": first}]).raise_for_status()
    # Release 1.4 kept just pending:<stamp> for a local deletion. Its report may have
    # existed only on that phone. Even a single server UUID with that start time is unproven.
    deletion = f"legacy-{stamp}"
    result = send_modern(client, key, removed=[deletion]).json()
    assert result["unconfirmedRemovals"] == [deletion] and result["entries"][0]["lessonId"] == first
    send_modern(client, key, entries=[report(stamp) | {"lessonId": second}]).raise_for_status()
    result = send_modern(client, key, removed=[deletion], entries=[report(stamp) | {"lessonId": deletion}]).json()
    assert result["unconfirmedRemovals"] == [deletion]
    assert {entry["lessonId"] for entry in result["entries"]} == {first, second, deletion}


def test_offline_legacy_report_with_same_stamp_keeps_own_identity_in_modern_sync(record_service):
    phone, (key, _), _ = record_service
    client = phone()
    uuid_entry = report(32) | {"lessonId": str(uuid4())}
    legacy_entry = report(32) | {"lessonId": "legacy-32", "seconds": 1234}
    assert send_modern(client, key, entries=[uuid_entry]).is_success
    result = send_modern(client, key, entries=[legacy_entry], flagged=["legacy-32"]).json()
    assert {e["lessonId"] for e in result["entries"]} == {uuid_entry["lessonId"], "legacy-32"}
    assert result["flagged"] == ["legacy-32"]
    result = send_modern(client, key, **observed_removal(client, key, "legacy-32")).json()
    assert result["reviewDeleted"] == ["legacy-32"] and result["entries"][0]["lessonId"] == uuid_entry["lessonId"]


def test_database_upgrade_preserves_released_snapshot_and_profile(record_service):
    phone, (key, _), directory = record_service
    owner = hashlib.sha256(key.encode()).hexdigest()
    old = directory / "previous.sqlite3"
    path = directory / "learning.sqlite3"
    saved_profile = {"stage": "Primary school", "language": "English", "support": "Spoken only",
                     "revision": 7, "goal": "Review later"}
    with closing(sqlite3.connect(old)) as db, db:
        db.executescript("""
            CREATE TABLE practice(owner TEXT, started INTEGER, entry TEXT, flagged INTEGER,
                                  changed INTEGER, PRIMARY KEY(owner, started));
            CREATE INDEX practice_changes ON practice(owner, changed);
            CREATE TABLE sync_history(owner TEXT, version INTEGER, token TEXT, PRIMARY KEY(owner, version));
            CREATE TABLE preferences(owner TEXT PRIMARY KEY, revision INTEGER, data TEXT);
        """)
        db.executemany("INSERT INTO practice VALUES(?,?,?,?,?)",
                       [(owner, 100, json.dumps(report(100)), 1, 1), (owner, 99, None, 0, 2)])
        db.execute("INSERT INTO preferences VALUES(?,?,?)", (owner, 7, json.dumps(saved_profile)))
        db.execute("INSERT INTO sync_history VALUES(?,?,?)", (owner, 2, "c" * 32))
    original = {"cursor": 2, "syncToken": "c" * 32}
    # Exercise restoring an old file at the same already-opened path (including in-place backup).
    with phone() as client:
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        with closing(sqlite3.connect(old)) as source, closing(sqlite3.connect(path)) as target:
            source.backup(target)
        snapshot = send_modern(client, key).json()
        assert snapshot["cursor"] == 2 and snapshot["syncToken"] == original["syncToken"]
        assert snapshot["entries"][0]["lessonId"] == "legacy-100"
        assert snapshot["reviewDeleted"] == ["legacy-99"] and snapshot["flagged"] == ["legacy-100"]
        token = snapshot["profile"]["versionToken"]
        assert snapshot["profile"] == saved_profile | {"versionToken": token}
        assert len(token) == 32
        assert send_modern(client, key, original).json()["fullSnapshot"] is False
        assert send(client, key).json()["code"] == "upgrade_required"


@pytest.mark.parametrize("modern", [False, True])
def test_archived_report_flag_echo_accepts_older_json_defaults(record_service, modern):
    phone, (key, _), directory = record_service
    owner = hashlib.sha256(key.encode()).hexdigest()
    original = report(150) | {"practice": None, "attempts": None, "check": None}
    with closing(sqlite3.connect(directory / "learning.sqlite3")) as db, db:
        db.execute("CREATE TABLE practice(owner TEXT, started INTEGER, entry TEXT, flagged INTEGER DEFAULT 0,"
                   " PRIMARY KEY(owner, started))")
        db.execute("INSERT INTO practice(owner, started, entry) VALUES(?,?,?)", (owner, 150, json.dumps(original)))
    client = phone()
    request = send_modern if modern else send
    restored = request(client, key).json()["entries"]
    reference = "legacy-150" if modern else 150
    flagged = request(client, key, entries=restored, flagged=[reference]).json()
    assert flagged["flagged"] == [reference] and flagged["entries"] == restored
    assert request(client, key, entries=[restored[0] | {"questions": 99}]).status_code == 409


def test_report_conflict_rolls_back_other_writes_and_profile_receipt(record_service):
    phone, (key, _), _ = record_service
    client = phone()
    known = report(120) | {"lessonId": str(uuid4())}
    extra = report(121) | {"lessonId": str(uuid4())}
    before = send_modern(client, key, entries=[known]).json()
    edit = {"stage": "High school", "language": "English", "support": "Spoken only",
            "revision": 0, "goal": "Review later", "mutationId": str(uuid4())}
    reply = send_modern(client, key, entries=[extra, known | {"seconds": 250}], profile=edit)
    assert reply.status_code == 409 and reply.json()["lessonId"] == known["lessonId"]
    assert send_modern(client, key).json() == before
    retry = send_modern(client, key, entries=[extra], profile=edit).json()
    assert retry["profileAccepted"] and retry["profile"]["revision"] == 1


@pytest.mark.parametrize("same_content", [True, False])
def test_unproven_legacy_upload_never_receives_a_destructive_acknowledgement(record_service, same_content):
    phone, (key, sibling), _ = record_service
    client = phone()
    original = legacy_report(314) | {"seconds": 30}
    send_modern(client, key, entries=[original]).raise_for_status()
    deleted = send_modern(client, key, **observed_removal(client, key, "legacy-314")).json()
    incoming = original if same_content else original | {"seconds": 91}
    unrelated = report(315) | {"lessonId": str(uuid4())}
    for _ in range(2):
        result = send_modern(client, key, deleted, entries=[incoming, unrelated], flagged=["legacy-314"]).json()
        assert result["reviewDeleted"] == ["legacy-314"] and result["removed"] == result["flagged"] == []
        assert [e["lessonId"] for e in result["entries"]] == [unrelated["lessonId"]]
    assert send_modern(client, sibling).json()["reviewDeleted"] == []


@pytest.mark.parametrize("record_format", [1, 2])
def test_older_protocols_upgrade_before_unsafe_writes_or_snapshots(record_service, record_format):
    phone, (key, _), _ = record_service
    client = phone()
    initial = send_modern(client, key, entries=[legacy_report(314)]).json()
    # Safe requests retain the negotiated wire format.
    compatible = send_modern(client, key, record_format=record_format).json()
    assert compatible["format"] == record_format and "reviewDeleted" not in compatible
    deleted = send_modern(client, key, **observed_removal(client, key, "legacy-314")).json()
    new = report(500) if record_format == 1 else legacy_report(500)
    old = report(314) if record_format == 1 else legacy_report(314)
    # The full/delta response may hit unsent work; an exact cursor still exposes a touched tombstone.
    for cursor, payload in ((None, [new]), (initial, [new]), (deleted, [new, old | {"seconds": 91}])):
        reply = send_modern(client, key, cursor, record_format=record_format, entries=payload)
        assert reply.status_code == 409 and reply.json()["code"] == "upgrade_required"
        assert "lessonId" not in reply.json() and "removed" not in reply.json()
    assert send_modern(client, key).json()["entries"] == []


def test_live_collision_replacement_converges_across_retries_and_respects_deletion(record_service):
    phone, (key, sibling), _ = record_service
    first, second = phone(), phone()
    original = legacy_report(810)
    different = original | {"seconds": 88}
    for learner in (key, sibling):
        send_modern(first, learner, entries=[original]).raise_for_status()
    ids = []
    for device, learner in ((first, key), (second, key), (second, sibling)):
        reply = send_modern(device, learner, entries=[different])
        assert reply.status_code == 409 and reply.json()["format"] == 4
        ids.append(reply.json()["replacementId"])
    assert ids[0] == ids[1] and ids[0] != ids[2]
    separately = different | {"lessonId": ids[0]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert all(pool.map(lambda client: send_modern(client, key, entries=[separately], flagged=[ids[0]]).is_success,
                            (first, second)))
    saved = send_modern(first, key).json()
    assert len(saved["entries"]) == 2 and saved["flagged"] == [ids[0]]
    send_modern(first, key, removed=[ids[0]]).raise_for_status()
    retry = send_modern(second, key, entries=[separately]).json()
    assert retry["removed"] == [ids[0]] and [e["lessonId"] for e in retry["entries"]] == ["legacy-810"]


@pytest.mark.parametrize("record_format", [1, 2, 3, 4])
def test_offline_deletion_of_a_different_legacy_report_cannot_erase_the_live_row(record_service, record_format):
    phone, (key, _), _ = record_service
    client = phone()
    original = legacy_report(314) | {"seconds": 30}
    state = send_modern(client, key, entries=[original], flagged=["legacy-314"]).json()
    # A different phone deleted its own 91-second copy offline. Only a timestamp survived.
    reference = 314 if record_format == 1 else "legacy-314"
    response = send_modern(client, key, state, record_format=record_format, removed=[reference])
    if record_format < 4:
        assert response.status_code == 409 and response.json()["code"] == "upgrade_required"
    else:
        result = response.json()
        assert result["unconfirmedRemovals"] == ["legacy-314"] and result["reviewDeleted"] == []
        assert result["entries"][0]["seconds"] == 30 and result["flagged"] == ["legacy-314"]
    confirmed = send_modern(client, key).json()
    assert confirmed["entries"][0]["seconds"] == 30
    assert confirmed["cursor"] == state["cursor"]


def test_removal_receipt_is_bound_to_the_learner_lesson_content_and_snapshot(record_service):
    phone, (owner, sibling), directory = record_service
    client = phone()
    pair = [legacy_report(11), legacy_report(12)]
    initial = send_modern(client, owner, entries=pair).json()
    other = send_modern(client, sibling, entries=pair).json()
    receipts = initial["legacyDeleteTokens"]
    for wrong in (receipts["legacy-12"], other["legacyDeleteTokens"]["legacy-11"], "f" * 80):
        response = send_modern(client, owner, removed=["legacy-11"], legacyDeleteTokens={"legacy-11": wrong}).json()
        assert response["unconfirmedRemovals"] == ["legacy-11"] and response["reviewDeleted"] == []
    # A restored branch can have the same legacy key but different live content.
    with sqlite3.connect(directory / "learning.sqlite3") as db:
        db.execute("UPDATE practice SET entry=json_set(entry,'$.seconds',91) WHERE owner=? AND lesson_id='legacy-11'",
                   (hashlib.sha256(owner.encode()).hexdigest(),))
    stale = send_modern(client, owner, removed=["legacy-11"], legacyDeleteTokens={"legacy-11": receipts["legacy-11"]}).json()
    assert stale["unconfirmedRemovals"] == ["legacy-11"] and stale["entries"][1]["seconds"] == 91
    # Deletions on an expired cursor are deliberately returned for fresh confirmation.
    with sqlite3.connect(directory / "learning.sqlite3") as db:
        db.execute("DELETE FROM sync_history WHERE owner=?", (hashlib.sha256(owner.encode()).hexdigest(),))
    outdated = send_modern(client, owner, removed=["legacy-11"], legacyDeleteTokens={"legacy-11": stale["legacyDeleteTokens"]["legacy-11"]}).json()
    assert outdated["unconfirmedRemovals"] == ["legacy-11"]
    proof = {"legacyDeleteTokens": {"legacy-11": outdated["legacyDeleteTokens"]["legacy-11"]}}
    for _ in range(2):
        saved = send_modern(client, owner, removed=["legacy-11"], **proof).json()
        assert saved["reviewDeleted"] == ["legacy-11"] and saved["unconfirmedRemovals"] == []
        assert "legacy-11" not in saved["legacyDeleteTokens"]


def test_refused_legacy_delete_allows_independent_sync_and_does_not_reserve_an_unknown_stamp(record_service):
    phone, (key, _), _ = record_service
    client = phone()
    unrelated = report(99) | {"lessonId": str(uuid4())}
    result = send_modern(client, key, removed=["legacy-14"], entries=[unrelated]).json()
    assert result["unconfirmedRemovals"] == ["legacy-14"]
    assert result["reviewDeleted"] == [] and result["entries"][0]["lessonId"] == unrelated["lessonId"]
    returned = send_modern(client, key, entries=[legacy_report(14)]).json()
    assert {row["lessonId"] for row in returned["entries"]} == {unrelated["lessonId"], "legacy-14"}
