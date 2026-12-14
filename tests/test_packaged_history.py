"""Exercise shared-lesson handoff against the record API with two synthetic credentials."""

import hashlib
import json
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from scripts import packaged_history as history
from scripts.android_package import PACKAGE, PHONE_PACKAGE
from scripts.measure_history import create_record_app


def exported(entry):
    check = {"question": "3/4 = ?/8", "gap": None, **{k: entry["check"][k] for k in
             ("result", "reasoningStatus", "elapsedDays", "comparison")}}
    return entry | {"check": check, "attempts": [check], "kind": "EduLens home practice", "pending": False,
                    "flagged": True, "practice": {"topic": "Equivalent fractions", "activity":
                    "Draw two strips of the same length. Choose a fraction, then show the same amount using smaller equal parts."}}


def test_export_accepts_only_family_facing_topic_fields_when_source_contains_more(tmp_path, monkeypatch):
    _, entry = history.pair()
    data = exported(entry)
    catalog = tmp_path / "data/curriculum/practice"
    catalog.mkdir(parents=True)
    topic = data["practice"] | {"reviewNotes": "private curriculum notes"}
    (catalog / "school_practice.json").write_text(json.dumps({entry["practice"]: topic}))
    (catalog / "fraction_checks.json").write_text(json.dumps([
        {"id": entry["check"]["item"], "display": data["check"]["question"]}]))
    monkeypatch.setattr(history, "ROOT", tmp_path)
    history.check_export_contents(data, entry)
    with pytest.raises(RuntimeError, match="unexpected data") as error:
        history.check_export_contents(data | {"practice": topic}, entry)
    assert topic["reviewNotes"] not in str(error.value)


@pytest.mark.parametrize("responded", [True, False])
def test_export_retains_a_legacy_response_without_inventing_one(responded):
    _, entry = history.pair()
    data = exported(entry)
    data["check"]["responded"] = responded
    with pytest.raises(RuntimeError):
        history.check_export_contents(data, entry)
    entry["check"]["responded"] = responded
    history.check_export_contents(data, entry)
    del data["check"]["responded"]
    with pytest.raises(RuntimeError):
        history.check_export_contents(data, entry)


@pytest.mark.parametrize("damage", ["extra", "topic", "question", "other counts", "duplicate", "pending",
                                     "typed count", "integer flag", "history", "missing field"])
def test_compares_every_exported_field_without_repeating_private_contents(damage):
    _, entry = history.pair()
    data = exported(entry)
    history.check_export_contents(data, entry)
    private = "private-fixture-text"
    if damage == "extra":
        data["recordKey"] = private
    elif damage == "topic":
        data["practice"]["activity"] = private
    elif damage == "question":
        data["check"]["question"] = private
    elif damage == "other counts":
        data["questions"] += 1
    elif damage == "pending":
        data["pending"] = True
    elif damage == "typed count":
        data["heard"] = float(entry["heard"])
    elif damage == "integer flag":
        data["guided"] = 1
    elif damage == "history":
        data["attempts"].append(data["check"])
    elif damage == "missing field":
        del data["started"]
    with pytest.raises(RuntimeError) as error:
        if damage == "duplicate":
            json.loads('{"check":{"question":"private-fixture-text","question":"3/4 = ?/8"}}',
                       object_pairs_hook=history.unique_fields)
        else:
            history.check_export_contents(data, entry)
    assert private not in str(error.value) and entry["lessonId"] not in str(error.value)


def guest_tree(package, *, stale="", enabled=True, field_text="", controls=("close", "key", "restore"),
               restore_enabled=False):
    root = ET.Element("hierarchy")
    if "close" in controls:
        ET.SubElement(root, "node", {"package": package, "class": "android.widget.Button", "content-desc": "Close record settings",
                                     "enabled": "true", "bounds": "[1,2][3,4]"})
    if "key" in controls:
        ET.SubElement(root, "node", {"package": package, "class": "android.widget.EditText", "text": field_text,
                                     "content-desc": "Learner key", "enabled": "true", "bounds": "[1,5][3,7]"})
    if "restore" in controls:
        ET.SubElement(root, "node", {"package": package, "class": "android.widget.Button", "content-desc": "Open and restore record",
                                     "enabled": str(restore_enabled).lower(), "bounds": "[1,8][3,10]"})
    if stale:
        ET.SubElement(root, "node", {"package": package, "content-desc": stale,
                                     "enabled": str(enabled).lower(), "bounds": "[1,2][3,4]"})
    return root


@pytest.mark.parametrize("label", ["Earlier lesson", "Delete report · 12/12/2026 · Phone stand · 13s",
                                  "Export this report", "Sync learner record", "Mark result for review", "Save preferences",
                                  "Edit learner preferences", "Load current preferences", "High school · English · Review later"])
def test_guest_record_excludes_even_disabled_controls(label):
    for enabled in (True, False):
        root = guest_tree(PHONE_PACKAGE, stale=label, enabled=enabled)
        with pytest.raises(RuntimeError, match="closed learner"):
            history.closed_record_page(root, PHONE_PACKAGE, set())


def test_guest_form_checks_only_the_selected_package_and_requires_an_empty_key():
    root = guest_tree(PACKAGE, stale="Last lesson")
    seen = set()
    assert not history.closed_record_page(root, PHONE_PACKAGE, seen) and not seen
    history.closed_record_page(guest_tree(PHONE_PACKAGE, field_text="Learner key"), PHONE_PACKAGE, seen)
    assert seen == {"Close record settings", "Learner key", "Open and restore record"}
    with pytest.raises(RuntimeError, match="key remained"):
        history.closed_record_page(guest_tree(PHONE_PACKAGE, field_text="••••"), PHONE_PACKAGE, set())


class Documents:
    """Respond only to the private file operations made by the rehearsal."""

    def __init__(self):
        self.files = {}
        self.paths = set()
        self.removals = 0

    @contextmanager
    def reverse(self, port, address):
        assert (port, address) == (8000, "127.0.0.1:8001")
        yield

    def run(self, *args):
        *command, path = args
        assert path.startswith("/sdcard/Download/edulens-home-practice-") and path.endswith(".json")
        self.paths.add(path)
        if command == ["shell", "test", "!", "-e"]:
            assert path not in self.files
        elif command in (["exec-out", "cat"], ["shell", "sha256sum"]):
            if path not in self.files:
                raise RuntimeError("Expected the separate exported report.")
            if command == ["shell", "sha256sum"]:
                return hashlib.sha256(self.files[path].encode()).hexdigest() + "  " + path
            return self.files[path].strip()
        else:
            assert command == ["shell", "rm", "-f"]
            self.files.pop(path, None)
            self.removals += 1


@pytest.fixture
def handoff(monkeypatch):
    clients = {}
    events = []
    state = {}
    documents = Documents()

    @contextmanager
    def local_server(**settings):
        assert settings["application"] == "scripts.measure_history:create_record_app"
        assert settings["OPENAI_API_KEY"] == settings["EDULENS_REALTIME_MODEL"] == ""
        for field in ("EDULENS_RECORD_DB", "EDULENS_RECORD_KEY_HASHES", "PYTHON_DOTENV_DISABLED"):
            monkeypatch.setenv(field, settings[field])
        assert not Path(settings["EDULENS_RECORD_DB"]).exists()
        yield "127.0.0.1:8001"
        assert sorted(settings["EDULENS_RECORD_KEY_HASHES"].split(",")) == sorted(
            hashlib.sha256(key.encode()).hexdigest() for key in clients)

    def client(host, key):
        assert host == "127.0.0.1:8001"
        api = TestClient(create_record_app(), client=("127.0.0.1", 1234), headers={"Authorization": f"Bearer {key}"})
        api.params = httpx.QueryParams({"format": 4})
        clients[key] = api
        return api

    class Screen:
        def __init__(self, device, package):
            self.emulator, self.package = device, package
            self.learner = self.key = self.selected = None
            self.opens = self.closes = 0

        def launch(self):
            assert self.learner is None

        def snapshot(self):
            return history.sync(clients[self.learner])[0]

        def current(self):
            rows = self.snapshot()["entries"]
            return next(row for row in rows if row["lessonId"] == self.selected) if self.selected else rows[0]

        def fill_learner_key(self, key):
            assert self.learner is None
            self.key = key

        def wait(self, text, **_):
            if text == "This lesson is no longer available":
                assert self.selected in self.snapshot()["removed"]
            elif text == "Family correction":
                assert self.current()["lessonId"] in self.snapshot()["flagged"]
            elif text == "The answer matched. A response was recorded. The method was not graded.":
                assert "check" not in self.current()
                assert self.current()["attempts"] == [{"item": 8, "result": "matched", "responded": True}]
            elif text in ("Phone stand · 37s", "Glasses · 9s"):
                if text == "Phone stand · 37s" or self.selected or self.opens == 3:
                    assert self.current()["seconds"] == (37 if text == "Phone stand · 37s" else 9)
            elif text == "Mark result for review":
                assert self.current()["lessonId"] not in self.snapshot()["flagged"]
            elif text == "Use a separate learner key for each student.":
                assert self.learner is None
            return text

        def tap(self, text):
            if text == "Open and restore record":
                self.learner = self.key
                self.selected = None
                self.opens += 1
                events.append(("open", list(clients).index(self.key)))
            elif text == "Close learner record":
                self.learner = self.key = self.selected = None
                self.closes += 1
                events.append(("close", self.closes))
            elif text == "Phone stand · 13s":
                self.selected = next(r["lessonId"] for r in self.snapshot()["entries"] if r["seconds"] == 13)
            elif text == "Mark result for review":
                target = self.current()["lessonId"]
                history.sync(clients[self.learner], flagged=[target])
                if self.opens == 2 and state.get("fault") == "also changed first":
                    history.sync(next(iter(clients.values())), flagged=[target])
            elif text == "Save":
                assert len(documents.paths) == 1
                contents = exported(self.current())
                if state.get("fault") == "private export":
                    contents["recordKey"] = self.learner
                documents.files[next(iter(documents.paths))] = json.dumps(contents)
            elif text == "Delete":
                history.sync(clients[self.learner], removed=[self.selected])
                if state.get("fault") == "export disappeared":
                    documents.files.clear()
                elif state.get("fault") == "export modified":
                    documents.files[next(iter(documents.paths))] += "\n"
            elif text == "Show latest lesson":
                self.selected = None

        def wait_for(self, description, locate, **_):
            assert self.learner is None
            stale = "Export this report" if state.get("fault") == "stale control" else ""
            assert locate(guest_tree(self.package, controls=("close",), stale=stale)) is None
            assert locate(guest_tree(self.package, controls=("key",))) is None
            fault = state.get("fault")
            bottom = guest_tree(self.package, controls=() if fault == "missing restore" else ("restore",),
                                stale="Unrecognized learner detail" if fault == "below form" else "",
                                restore_enabled=fault == "enabled restore")
            if fault == "missing restore":
                # At the bottom without a restore control, the empty key is still on screen.
                bottom = guest_tree(self.package, controls=("key",))
                locate(bottom)
            else:
                assert locate(bottom) is None
            assert locate(bottom) is not None
            events.append(("guest", self.closes))

        def close(self):
            events.append(("end", self.opens))

    monkeypatch.setattr(history, "local_server", local_server)
    monkeypatch.setattr(history, "learner_client", client)
    monkeypatch.setattr(history, "Screen", Screen)
    return documents, clients, events, state


@pytest.mark.parametrize("package", [PACKAGE, PHONE_PACKAGE])
def test_reopens_correct_learner_and_proves_only_one_record_was_flagged(handoff, package, capsys):
    documents, clients, events, _ = handoff
    result = history.rehearse(documents, package)
    assert result == {"learners": 2, "recordCloses": 2, "firstRecordRestored": True, "sharedLessonIdIsolated": True,
                      "exportSurvivedReportDeletion": True, "exportRemoved": True}
    assert events == [("open", 0), ("close", 1), ("guest", 1), ("open", 1), ("close", 2), ("guest", 2),
                      ("open", 0), ("end", 3)]
    assert documents.removals == 1 and not documents.files and len(documents.paths) == 1
    output = capsys.readouterr().out + json.dumps(result)
    assert all(key not in output for key in clients)
    assert all(path not in output for path in documents.paths)


@pytest.mark.parametrize(("fault", "message"), [
    ("also changed first", "Switching learners"), ("private export", "unexpected data"),
    ("export disappeared", "separate exported report"), ("export modified", "changed or removed"),
    ("stale control", "closed learner"),
    ("below form", "below the closed learner"), ("missing restore", "disabled restore"),
    ("enabled restore", "incorrectly enabled"),
])
def test_handoff_rejects_interference_and_removes_the_temporary_export(handoff, fault, message, capsys):
    documents, clients, events, state = handoff
    state["fault"] = fault
    with pytest.raises(RuntimeError, match=message) as error:
        history.rehearse(documents, PACKAGE)
    assert events[-1][0] == "end" and documents.removals == 1 and not documents.files
    assert "passed" not in capsys.readouterr().out
    assert all(key not in str(error.value) for key in clients)
