"""Original audit cases that need their own end-to-end inputs or legacy wire contract."""

import hashlib
import sqlite3
from contextlib import closing

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.ai.catalog import CHECKS
from src.ai.fraction_lesson import FractionLesson
from src.api.learning_records import router


@pytest.mark.parametrize("page,expected_item,answer,method", [
    ("2x+3=11", "3x + 2 = 17", "five", "Seventeen minus two is fifteen, and fifteen divided by three is five"),
    ("x+5=9", "x + 7 = 11", "four", "I subtracted seven from both sides to get four"),
])
def test_independent_method_after_confirming_a_different_equation(page, expected_item, answer, method):
    lesson = FractionLesson()
    lesson.page_reply(page)
    assert lesson.turn("yes")["guided"]
    offered = lesson.turn("my turn")["check"]
    assert CHECKS[offered["item"]]["display"] == expected_item
    assert lesson.turn(answer)["check"]["result"] == "matched"
    evidence = lesson.turn(method)["check"]
    assert evidence["result"] == "matched" and evidence["reasoningStatus"] == "valid"


@pytest.fixture
def legacy_record(tmp_path, monkeypatch):
    key = "fictional-legacy-learner-for-the-offline-audit-only"
    path = tmp_path / "learner.sqlite3"
    monkeypatch.setenv("EDULENS_RECORD_DB", str(path))
    monkeypatch.setenv("EDULENS_RECORD_KEY_HASHES", hashlib.sha256(key.encode()).hexdigest())
    app = FastAPI()
    app.include_router(router)
    with TestClient(app, client=("127.0.0.1", 12345)) as client:
        def send(**changes):
            return client.post("/api/v1/learning-record/sync", headers={"Authorization": "Bearer " + key}, json=changes)

        yield send, path


def test_old_preference_wire_retries_and_rejects_a_sibling_restore_branch(legacy_record, tmp_path):
    send, live = legacy_record
    first = {"revision": 0, "stage": "High school", "language": "English",
             "goal": "Review later", "support": "Spoken only"}
    common = send(profile=first).json()["profile"]
    # A released phone lost the first reply and has no mutation UUID to replay.
    retry = send(profile=first).json()
    assert retry["profileAccepted"] is True and retry["profile"] == common
    with closing(sqlite3.connect(live)) as db, closing(sqlite3.connect(tmp_path / "snapshot.sqlite3")) as snapshot:
        db.backup(snapshot)
        old_draft = send(profile=common | {"support": "Slower speech"}).json()["profile"]
        snapshot.backup(db)
    current = send(profile=common | {"stage": "Middle school"}).json()["profile"]
    assert current["revision"] == old_draft["revision"] and current["versionToken"] != old_draft["versionToken"]
    blocked = send(profile=old_draft | {"goal": "Practise on my own"}).json()
    assert blocked["profileAccepted"] is False and send().json()["profile"] == current


def test_older_phones_see_a_same_clock_collision_before_any_deletion(legacy_record):
    send, _ = legacy_record
    first = {"started": 123456789, "source": "glasses", "seconds": 24, "questions": 4, "answers": 3, "cues": 1}
    assert send(entries=[first]).is_success
    second = first | {"source": "phone_stand", "answers": 2, "cues": 0}
    assert send(entries=[second]).status_code == 409
    stored = send().json()["entries"]
    assert len(stored) == 1 and stored[0]["source"] == "glasses" and stored[0]["answers"] == 3
