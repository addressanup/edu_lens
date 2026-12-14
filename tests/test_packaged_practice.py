"""Run the packaged exercise against the in-process product lesson and record endpoints."""

import hashlib
import json
import time
from contextlib import ExitStack
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from scripts import packaged_practice as practice
from scripts.android_package import PACKAGE, PHONE_PACKAGE
from scripts.measure_history import sync
from src.api.main import app

START = 1_800_000_000
KEYS = ("a1" * 24, "b2" * 24)


class SimulatedPhone:
    """Simulate only the Android controls, local journal, and bridge to the two real routes."""

    def __init__(self, package, clients, lesson, stack, fault):
        self.package, self.clients, self.lesson, self.stack, self.fault = package, clients, lesson, stack, fault
        self.emulator = self
        self.launches = self.lessons = self.turn = self.view = 0
        self.connected = self.active = self.pending = self.closed = False
        self.words = self.reply = ""
        self.owner = self.key = None
        self.rows = []
        self.flagged = []
        # Simulate only the on-device duration of these three lessons, all on today's date.
        self.clock = int(time.time()) - 1000

    def run(self, *args):
        if args[:3] == ("shell", "input", "text"):
            self.words = args[3].replace("%s", " ")
        elif args == ("shell", "date", "+%s"):
            return str(self.clock)
        else:
            assert args == ("shell", "am", "force-stop", self.package) and self.rows and not self.active
            self.connected = False

    def launch(self):
        self.launches += 1

    def close(self):
        self.closed = True

    def fill_learner_key(self, key):
        assert key in KEYS and not self.connected
        self.key = key

    def permission(self, name):
        assert self.lessons == 1 and name == "permission_allow_foreground_only_button"

    def hide_keyboard(self):
        pass

    def wait(self, label, *, widget=None, **_):
        if widget:
            assert widget == "android.widget.EditText" and (not label or self.words == label)
        elif label == "Camera on. Built-in practice only.":
            return {"text": self.ready_text}
        elif self.active and label not in ("Send", "End lesson"):
            if label not in self.reply:
                raise RuntimeError("The expected lesson reply was not displayed.")
        elif label == "1 pending.":
            assert self.pending and not self.connected
        elif label.startswith("Confirmed lessons"):
            assert self.connected and not self.pending
        elif label in ("Last lesson", "Earlier lesson"):
            assert self.rows and ((self.view == 0) == (label == "Last lesson"))
        elif label.startswith("Without tutor hints"):
            displays = {0: "3/4 = ?/8", 5: "2:3 = 6:?", 6: "5:15 = 15:?"}
            assert label == "Without tutor hints · " + displays[self.rows[self.view]["check"]["item"]]
        elif label.startswith("The answer matched."):
            valid = self.rows[self.view]["check"]["reasoningStatus"] == "valid"
            assert ("Explained a matching method." in label) == valid
        elif label.startswith("Different setting or form"):
            assert self.rows[self.view]["check"]["comparison"] == "different"
        return label

    def tap(self, label):
        first, second = self.clients
        if label == "Start phone-stand lesson":
            self.begin()
        elif label == "Send":
            self.send_turn()
        elif label == "End lesson":
            self.socket.send_json({"type": "end"})
            self.active = False
            self.rows.insert(0, {"lessonId": str(uuid4()), "started": self.clock * 1000 + 400, "seconds": 70, "heard": 0,
                                 "displayed": self.turn, "answers": self.turn, "questions": self.turn, "cues": 0,
                                 "source": "phone_stand", "guided": self.guided, "practice": self.topic, "check": self.check,
                                 "attempts": [self.check]})
            self.clock += 80
        elif label == "Sync learner record":
            assert self.connected and not self.active
            entry = self.rows[0]
            if self.lessons == 3 and self.fault == "missing comparison":
                check = {k: v for k, v in entry["check"].items() if k != "comparison"}
                entry = entry | {"check": check, "attempts": [check]}
            changes = {"entries": [entry]}
            if self.lessons == 3 and self.fault == "flagged earlier gap":
                changes["flagged"] = [self.rows[1]["lessonId"]]
            sync(self.clients[self.owner], **changes)
            if self.lessons == 3 and self.fault == "return affected first":
                sync(first, entries=[entry])
        elif label == "Mark result for review":
            assert self.owner == 0 and not self.connected and self.launches == 2
            self.pending = True
            if self.fault == "early upload":
                sync(first, flagged=[self.rows[0]["lessonId"]])
        elif label == "Open and restore record":
            self.connected = True
            self.owner = KEYS.index(self.key)
            if self.pending:
                assert self.owner == 0
                entry = self.rows[0]
                if self.fault != "lost correction":
                    sync(first, flagged=[entry["lessonId"]])
                if self.fault == "wrong learner":
                    sync(second, entries=[entry], flagged=[entry["lessonId"]])
                self.pending = False
            record, _ = sync(self.clients[self.owner])
            self.rows, self.flagged = record["entries"], record["flagged"]
            self.view = 0
        elif label == "Close learner record":
            self.owner, self.connected = None, False
            self.rows = []
        elif label == "Lesson 1 ·":
            assert self.owner == 1 and len(self.rows) == 2
            self.view = 1
        elif label == "Show latest lesson":
            self.view = 0
        else:
            assert label in ("Learner record", "Browse lesson history", "")

    def begin(self):
        assert self.connected and not self.active
        self.lessons += 1
        self.active, self.guided = True, False
        self.turn = 0
        self.check = self.topic = None
        self.socket = self.stack.enter_context(self.lesson.websocket_connect("/api/v1/glasses/live"))
        history = [{"started": row["started"], **row["check"]} for row in self.rows if row["lessonId"] not in self.flagged]
        self.socket.send_json({"type": "start", "scoreVersion": 2, "lesson": "fractions", "source": "phone_stand",
                               "reportTutorMode": True, "reportEarlierPractice": True, "lastAttempts": history})
        ready = self.socket.receive_json()
        assert ready["type"] == "ready" and ready["tutorMode"] == "built_in_only"
        self.ready_text = "Camera on. Built-in practice only."
        if (ready.get("earlierPractice") is True and self.fault != "missing return invitation"
                or self.fault == "wrong learner invitation" and self.lessons == 2):
            self.ready_text += " Say “check what I remember”."

    def send_turn(self):
        self.turn += 1
        words = self.words
        if self.fault == "incorrect method" and self.lessons == 1 and self.turn == 5:
            words = "I tripled both numbers"
        if self.fault == "wrong transfer method" and self.lessons == 3 and self.turn == 4:
            words = "I doubled both numbers"
        self.socket.send_json({"type": "ask", "id": self.turn, "text": words})
        speech = []
        while True:
            event = self.socket.receive_json()
            assert event["id"] == self.turn
            if event["type"] == "say":
                speech.append(event["text"])
            else:
                assert event["type"] == "done"
                self.check = event.get("check", self.check)
                self.guided |= event.get("guided", False)
                self.topic = event.get("practice", self.topic)
                break
        self.reply = " ".join(speech)
        self.words = ""
        self.socket.send_json({"type": "heard", "id": self.turn})


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setenv("EDULENS_RECORD_DB", str(tmp_path / "practice.sqlite3"))
    monkeypatch.setenv("EDULENS_RECORD_KEY_HASHES", ",".join(hashlib.sha256(k.encode()).hexdigest() for k in KEYS))
    monkeypatch.setenv("OPENAI_API_KEY", "")

    def exercise(package, fault=None, *, on_step=lambda _: None):
        caller = ("127.0.0.1", 10000)

        def learner(key):
            client = TestClient(app, client=caller, headers={"Authorization": "Bearer " + key})
            client.params = {"format": "4"}
            return client

        with (learner(KEYS[0]) as first, learner(KEYS[1]) as second, TestClient(app, client=caller) as lesson,
              ExitStack() as stack):
            phone = SimulatedPhone(package, (first, second), lesson, stack, fault)
            monkeypatch.setattr(practice, "Screen", lambda device, app_id: device)
            try:
                return practice.exercise(phone, package, KEYS, (first, second), on_step=on_step)
            finally:
                assert phone.closed
    return exercise


@pytest.mark.parametrize("package", [PACKAGE, PHONE_PACKAGE])
def test_real_builtin_scoring_survives_restart_and_corrects_only_the_original_record(run, package):
    progress = []
    proof = run(package, on_step=progress.append)
    step = practice.PracticeStep
    assert progress == [step.FIRST, step.CORRECTION, step.SWITCH, step.SECOND, step.REOPEN, step.RETURN, step.HISTORY]
    assert proof == {"typedTurns": 13, "scoredAttempts": 3, "answer": "matched", "method": "valid",
                     "restoredAfterRestart": True, "correctionIsolated": True,
                     "returnVisit": {"reviewedItem": 5, "initialMethod": "guessed_or_unclear", "guidedReview": True,
                                     "followUpItem": 6, "comparison": "different", "answer": "matched", "method": "valid",
                                     "unflaggedReports": 2}}
    assert all(key not in json.dumps(proof) for key in KEYS)


@pytest.mark.parametrize(("fault", "reason"), [
    ("incorrect method", "not displayed"), ("early upload", "confirmed server record"),
    ("lost correction", "original practice report"), ("wrong learner", "confirmed server record"),
    ("missing return invitation", "offered earlier practice"), ("wrong transfer method", "not displayed"),
    ("wrong learner invitation", "empty record"),
    ("missing comparison", "differs from the practice"), ("flagged earlier gap", "newly saved, unflagged"),
    ("return affected first", "confirmed server record"),
])
def test_practice_proof_requires_visible_correct_feedback_and_independent_confirmed_saves(run, fault, reason):
    progress = []
    with pytest.raises(RuntimeError, match=reason):
        run(PHONE_PACKAGE, fault, on_step=progress.append)
    step = practice.PracticeStep
    expected = {"incorrect method": step.FIRST, "early upload": step.CORRECTION,
                "lost correction": step.CORRECTION, "wrong learner": step.CORRECTION,
                "wrong learner invitation": step.SECOND, "missing return invitation": step.RETURN,
                "wrong transfer method": step.RETURN, "missing comparison": step.RETURN,
                "flagged earlier gap": step.RETURN, "return affected first": step.HISTORY}
    assert progress[-1] is expected[fault]


@pytest.mark.parametrize("damage", [
    {"lessonId": "legacy-1800000000000"}, {"started": 1}, {"seconds": 1800}, {"seconds": 0}, {"heard": 6},
    {"heard": True}, {"source": "glasses"}, {"answers": 4}, {"displayed": 5.0}, {"cues": False}, {"guided": 1},
    {"attempts": []}, {"check": {"item": False, "result": "matched", "reasoningStatus": "valid"}},
    {"transcript": "private test input"},
])
def test_rejects_substituted_or_unexpected_saved_lesson_fields(damage):
    check = {"item": 0, "result": "matched", "reasoningStatus": "valid"}
    entry = {"lessonId": str(uuid4()), "started": START * 1000, "seconds": 12, "heard": 3,
             "questions": 5, "answers": 5, "displayed": 5, "cues": 0, "source": "phone_stand", "guided": True,
             "practice": "equivalent_fractions", "check": check, "attempts": [check]}
    with pytest.raises(RuntimeError) as error:
        practice.saved_grade({"entries": [entry | damage], "flagged": [], "cursor": 1},
                             {"entries": [], "flagged": [], "cursor": 0}, practice.FRACTIONS, START, START + 75)
    assert "private test input" not in str(error.value)
