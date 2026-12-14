import hashlib
import secrets
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from scripts import android_package
from scripts import packaged_upgrade as upgrade
from scripts.measure_history import create_record_app


@pytest.mark.parametrize(("number", "description"), [(1, "Glasses · 17s"), (2, "Phone stand · 13s")])
def test_untied_history_rows_are_opened_before_checking_duration(number, description):
    taps = []

    def wait(label, **_kwargs):
        if len(taps) == 0:
            assert label == "Browse lesson history"
        elif len(taps) == 1:
            assert label == f"Lesson {number} ·"
        else:
            assert label in {"Earlier lesson", description}
        return label

    screen = SimpleNamespace(wait=wait, tap=taps.append)
    upgrade.open_earlier_lesson(screen, number, description)
    assert taps == ["Browse lesson history", f"Lesson {number} ·"]

    def wrong_details(label, **_kwargs):
        if label == description:
            raise RuntimeError("wrong report")
        return label

    screen.wait = wrong_details
    with pytest.raises(RuntimeError, match="wrong report"):
        upgrade.open_earlier_lesson(screen, number, description)


def test_verifies_signer_and_package_on_both_inputs_before_device_access(tmp_path, monkeypatch):
    old, new = tmp_path / "old.apk", tmp_path / "new.apk"
    for apk in (old, new):
        apk.write_bytes(b"synthetic fixture")
    verified = []
    monkeypatch.setattr(upgrade, "verify", lambda apk, signer: verified.append((apk, signer)))
    monkeypatch.setattr(android_package, "sdk_tool", lambda name: name)
    monkeypatch.setattr(upgrade, "Emulator", lambda: pytest.fail("Touched device before package validation"))

    def badging(args, **kwargs):
        package = upgrade.PACKAGE if args[-1] == str(old) else "other.app"
        return SimpleNamespace(returncode=0, stdout=f"package: name='{package}' versionCode='6' versionName='1.4.0'")

    monkeypatch.setattr(upgrade.subprocess, "run", badging)
    with pytest.raises(ValueError, match="application ID"):
        upgrade.rehearse(old, new, "pinned signer")
    assert verified == [(old, "pinned signer"), (new, "pinned signer")]


def test_rejects_changed_signer_before_device_access(tmp_path, monkeypatch):
    apk = tmp_path / "unsigned.apk"
    apk.touch()
    def reject(*_):
        raise ValueError("Wrong signer")

    monkeypatch.setattr(upgrade, "verify", reject)
    monkeypatch.setattr(upgrade, "Emulator", lambda: pytest.fail("Touched device before signer validation"))
    with pytest.raises(ValueError, match="Wrong signer"):
        upgrade.rehearse(apk, apk, "expected")


@pytest.mark.parametrize("candidate_version", [5, 6])
def test_rejects_non_upgrade_before_device_access(tmp_path, monkeypatch, candidate_version):
    versions = iter((6, candidate_version))
    monkeypatch.setattr(upgrade, "inspect_apk", lambda path, _: upgrade.Build(path, next(versions), "digest"))
    monkeypatch.setattr(upgrade, "Emulator", lambda: pytest.fail("Touched device before checking version"))
    with pytest.raises(ValueError, match="must be higher"):
        upgrade.rehearse(tmp_path / "old", tmp_path / "new", "expected")


@pytest.mark.parametrize("paths,digest,version,valid", [
    ("package:/data/app/~~one=/ai.edulens.student-x==/base.apk", "good", 6, True),
    ("package:/data/app/~~one=/ai.edulens.student-x==/base.apk", "wrong", 6, False),
    ("package:/data/app/~~one=/ai.edulens.student-x==/base.apk", "good", 5, False),
    ("package:/sdcard/other.apk", "good", 6, False),
])
def test_checks_installed_bytes_and_version(tmp_path, paths, digest, version, valid):
    def run(*args):
        return {"pm": paths, "sha256sum": digest + "  " + paths.removeprefix("package:"), "dumpsys": f"    versionCode={version} minSdk=29"}[args[1]]

    build = upgrade.Build(tmp_path / "old.apk", 6, "good")
    if valid:
        upgrade.verify_installed(SimpleNamespace(run=run), build)
    else:
        with pytest.raises(RuntimeError):
            upgrade.verify_installed(SimpleNamespace(run=run), build)


def test_seed_uses_legacy_storage_and_both_clients_read_same_results(tmp_path, monkeypatch):
    key = "temporary-key-for-the-synthetic-packaged-upgrade" * 2
    monkeypatch.setenv("EDULENS_RECORD_KEY_HASHES", hashlib.sha256(key.encode()).hexdigest())
    monkeypatch.setenv("EDULENS_RECORD_DB", str(tmp_path / "synthetic.sqlite3"))
    with TestClient(create_record_app(), client=("127.0.0.1", 12345)) as client:
        client.headers["Authorization"] = "Bearer " + key
        client.params = httpx.QueryParams({"format": 4})
        rows = upgrade.seed_history(client)
        old_snapshot = client.post(upgrade.ENDPOINT, params={"format": 1}, json={}).json()
        assert len(rows) == len(old_snapshot["entries"]) == 3
        assert all("lessonId" not in row for row in old_snapshot["entries"][:2])
        assert [row["lessonId"] for row in rows[:2]] == [f"legacy-{row['started']}" for row in old_snapshot["entries"][:2]]
        assert old_snapshot["entries"][2]["lessonId"] == rows[2]["lessonId"]
        assert rows[0]["started"] > rows[1]["started"]
        assert rows[0]["source"] == "phone_stand"


def sample_export():
    return {"lessonId": str(uuid4()), "kind": "EduLens home practice", "pending": True, "flagged": False,
            "started": 1_800_000_000_000, "seconds": 16, "source": "phone_stand", "questions": 1,
            "answers": 1, "displayed": 1, "heard": 0, "cues": 0, "guided": False,
            "attempts": [], "check": None, "practice": None}


def test_lesson_route_allows_built_in_turn_and_has_no_record_endpoint():
    with TestClient(upgrade.lesson_app(), client=("127.0.0.1", 12345)) as client:
        assert client.post(upgrade.ENDPOINT, json={}).status_code == 404
        with client.websocket_connect("/api/v1/glasses/live") as ws:
            ws.send_json({"type": "start", "lesson": "fractions", "source": "phone_stand"})
            assert ws.receive_json() == {"type": "ready"}
            ws.send_json({"type": "ask", "text": "equation example", "id": 1})
            assert "The example is" in ws.receive_json()["text"]
            assert ws.receive_json() == {"type": "done", "id": 1}
            ws.send_json({"type": "end"})


@pytest.mark.parametrize("field,value", [("pending", False), ("lessonId", "other"), ("questions", 2),
                                         ("started", None), ("heard", 2), ("check", {"item": 4}), ("answers", True), ("guided", 0)])
def test_offline_export_is_an_independent_record_baseline(field, value):
    exported = sample_export()
    with pytest.raises(RuntimeError):
        upgrade.expected_save(exported | {field: value}, exported["lessonId"])


@pytest.mark.parametrize("changes", [{"status": 500}, {"profileAccepted": False}, {"fault": None},
                                     {"deliveredBytes": 200}, {"deliveredBytes": 0}, {"deliveredBytes": 99}])
def test_requires_a_proven_commit_and_a_partial_body(changes):
    exchange = {"status": 200, "profileAccepted": True, "format": 4, "fault": "write",
                "deliveredBytes": 100, "responseBytes": 200}
    with pytest.raises(RuntimeError, match="acknowledgement"):
        upgrade.verify_cut([exchange | changes])


def test_committed_but_unacknowledged_four_edits_are_idempotent(tmp_path):
    key = secrets.token_hex(24)
    exported = sample_export()
    saved = upgrade.expected_save(exported, exported["lessonId"])
    with upgrade.record_service(tmp_path / "records.sqlite", key, 4) as client:
        rows = upgrade.seed_history(client)
        original, _, victim = rows
        upgrade.verify_before_upload(client, rows)
        baseline, _ = upgrade.sync(client)
        change = {"entries": [original, saved], "flagged": [original["lessonId"]], "removed": [victim["lessonId"]],
                  "profile": upgrade.PROFILE | {"revision": 0, "mutationId": str(uuid4())}}
        with (upgrade._recorder(client.base_url.netloc.decode()) as (host, exchanges),
              httpx.Client(base_url=f"http://{host}", headers=client.headers, trust_env=False) as cut):
            with pytest.raises(httpx.RemoteProtocolError):
                cut.post(upgrade.ENDPOINT, params={"format": 4, "since": baseline["cursor"],
                                                   "syncToken": baseline["syncToken"]}, json=change)
            upgrade.verify_cut(exchanges)
        committed, _ = upgrade.sync(client)
        upgrade.verify_committed(committed, rows, saved)
        for _ in range(2):
            retry, _ = upgrade.sync(client, **change)
            assert retry["profileAccepted"]
            assert upgrade.sync(client)[0] == committed

        for field, value in (("flagged", []), ("removed", []), ("entries", [saved, saved, rows[1]]),
                             ("entries", rows), ("reviewDeleted", ["legacy-1"]),
                             ("profile", committed["profile"] | {"revision": 2})):
            with pytest.raises(RuntimeError):
                upgrade.verify_committed(committed | {field: value}, rows, saved)
        wrong = deepcopy(committed)
        wrong["entries"][0]["heard"] = 1
        with pytest.raises(RuntimeError):
            upgrade.verify_committed(wrong, rows, saved)


def test_packaged_flow_keeps_data_across_install_and_restarts_after_lost_reply(tmp_path, monkeypatch):
    old, new = [upgrade.Build(tmp_path / filename, version, "digest") for filename, version in (("old", 6), ("new", 7))]
    events = []

    class Device:
        host = "offline"

        @contextmanager
        def reverse(self, port, address):
            assert port == 8000 and self.host == "offline"
            self.host = address
            try:
                yield
            finally:
                self.host = "offline"

        def run(self, *args, **kwargs):
            events.append((self.host, *args))
            if args[0] == "install":
                assert args == ("install", "-r", str(new.path))
                return "Success"

    device = Device()

    class Screen:
        def __init__(self, emulator):
            self.emulator = emulator

        def wait(self, text, **kwargs):
            events.append((device.host, "wait", text))
            return text

        def tap(self, node):
            pass

        def launch(self):
            pass

        def close(self):
            pass

    @contextmanager
    def recorder(upstream):
        assert upstream == "127.0.0.1:12345"
        yield "cut", ["receipt"]

    client = SimpleNamespace(base_url=httpx.URL("http://127.0.0.1:12345"))
    monkeypatch.setattr(upgrade, "Screen", Screen)
    monkeypatch.setattr(upgrade, "seed_history", lambda _: ["flag", "sibling", "delete"])
    monkeypatch.setattr(upgrade, "queue_changes", lambda screen, host: events.append((device.host, "queue", host)) or "save")
    monkeypatch.setattr(upgrade, "flagged_original", lambda screen: events.append((device.host, "flagged")))
    monkeypatch.setattr(upgrade, "verify_installed", lambda dev, build: events.append((dev.host, "verify", build.version)))
    monkeypatch.setattr(upgrade, "verify_before_upload", lambda *_: events.append((device.host, "unchanged")))
    monkeypatch.setattr(upgrade, "sync", lambda _: ({"snapshot": True}, {}))
    monkeypatch.setattr(upgrade, "verify_committed", lambda snap, rows, save: events.append((device.host, "compare", save)))
    monkeypatch.setattr(upgrade, "enter_key", lambda _, key, interrupted=False: events.append((device.host, "open", interrupted)))
    monkeypatch.setattr(upgrade, "verify_cut", lambda observed: events.append((device.host, "cut", observed)))
    monkeypatch.setattr(upgrade, "_recorder", recorder)
    upgrade.exercise(device, client, "lesson-only", "key", old, new)
    online = str(client.base_url)
    relevant = [event for event in events if event[1] not in {"wait", "shell"}]
    assert relevant == [("offline", "verify", 6), (online, "open", False), ("offline", "queue", "lesson-only"),
                        ("offline", "unchanged"), ("offline", "install", "-r", str(new.path)),
                        ("offline", "verify", 7), ("offline", "flagged"), ("offline", "unchanged"),
                        ("cut", "open", True), ("cut", "cut", ["receipt"]), ("offline", "compare", "save"),
                        (online, "open", False), (online, "compare", "save"), (online, "open", False),
                        (online, "compare", "save")]
    assert [event for event in events if event[1:4] == ("shell", "am", "force-stop")] == [
        ("offline", "shell", "am", "force-stop", upgrade.PACKAGE)] * 2
    assert events.count(("offline", "wait", "4 pending.")) == 2


@pytest.mark.parametrize("recovery", [5, 6, 7])
def test_recovery_must_be_higher_before_accessing_any_emulator(tmp_path, monkeypatch, recovery):
    versions = iter((6, 7, recovery))
    monkeypatch.setattr(upgrade, "inspect_apk", lambda p, _: upgrade.Build(p, next(versions), "digest"))
    monkeypatch.setattr(upgrade, "Emulator", lambda: pytest.fail("Touched device before recovery validation"))
    with pytest.raises(ValueError, match="higher version"):
        upgrade.rehearse(tmp_path / "old", tmp_path / "new", "expected", recovery_apk=tmp_path / "restore")


def test_inspects_packaged_settings_on_the_exact_bytes_for_installation(tmp_path, monkeypatch):
    apk = tmp_path / "signed.apk"
    apk.write_bytes(b"verified")
    build = upgrade.Build(apk, 7, hashlib.sha256(apk.read_bytes()).hexdigest())
    inspected = []
    monkeypatch.setattr(upgrade, "verify_glasses", lambda path: {"checked": path.read_bytes()})
    monkeypatch.setattr(upgrade, "verify_manifest", lambda path, refs: inspected.append((path, refs)))
    copy = upgrade.private_copy(build, tmp_path, "candidate", glasses=True)
    assert inspected == [(copy.path, {"checked": b"verified"})] and copy.path != apk
    apk.write_bytes(b"replaced")
    assert copy.path.read_bytes() == b"verified"
    with pytest.raises(RuntimeError, match="changed"):
        upgrade.private_copy(build, tmp_path, "recovery", glasses=True)
    assert len(inspected) == 1


def test_recovery_flag_only_is_interrupted_once_then_replays_with_valid_receipts(tmp_path):
    key = secrets.token_hex(24)
    exported = sample_export()
    saved = upgrade.expected_save(exported, exported["lessonId"])
    with upgrade.record_service(tmp_path / "records.sqlite", key, 4) as client:
        rows = upgrade.seed_history(client)
        first, second, victim = rows
        upgrade.sync(client, entries=[first, saved], flagged=[first["lessonId"]], removed=[victim["lessonId"]],
                     profile=upgrade.PROFILE | {"revision": 0, "mutationId": str(uuid4())})
        before, _ = upgrade.sync(client)
        upgrade.verify_committed(before, rows, saved)
        edit = {"entries": [second], "flagged": [second["lessonId"]]}
        params = {"format": 4, "since": before["cursor"], "syncToken": before["syncToken"]}
        with (upgrade._recorder(client.base_url.netloc.decode(), recovery_flag=True) as (host, exchanges),
              httpx.Client(base_url=f"http://{host}", headers=client.headers, trust_env=False) as cut):
            with pytest.raises(httpx.RemoteProtocolError):
                cut.post(upgrade.ENDPOINT, params=params, json=edit)
            observed = upgrade.verify_cut(exchanges, recovery=True)
            assert observed["deliveredBytes"] == observed["responseBytes"] // 2 > 0
            with pytest.raises(RuntimeError):
                upgrade.verify_cut(exchanges)
            confirmed, _ = upgrade.sync(client)
            upgrade.verify_recovered_change(before, confirmed, key)
            for _ in range(2):
                assert cut.post(upgrade.ENDPOINT, params=params, json=edit).status_code == 200
                assert upgrade.sync(client)[0] == confirmed
            assert [s["fault"] for s in exchanges] == ["recovery-flag", None, None]

        receipts = confirmed["legacyDeleteTokens"]
        swapped = dict(zip(receipts, reversed(list(receipts.values()))))
        for changes in ({"legacyDeleteTokens": swapped}, {"removed": []}, {"flagged": before["flagged"]},
                        {"entries": confirmed["entries"] + [victim]}, {"cursor": before["cursor"]},
                        {"syncToken": before["syncToken"]}, {"profile": confirmed["profile"] | {"revision": True}},
                        {"entries": [saved | {"started": saved["started"] + 1}, first, second]},
                        {"entries": [saved, saved, second]}, {"unconfirmedRemovals": [victim["lessonId"]]}):
            with pytest.raises(RuntimeError):
                upgrade.verify_recovered_change(before, confirmed | changes, key)
        with pytest.raises(RuntimeError):
            upgrade.verify_recovered_change(before, confirmed, "another-learner")


def test_recovery_install_checks_pending_and_restarts_twice_without_clearing_data(tmp_path, monkeypatch):
    events, audit = [], {}
    recovery = upgrade.Build(tmp_path / "recovery.apk", 8, "verified")
    before = {"cursor": 3}
    after = {"cursor": 4, "entries": [1, 2, 3], "flagged": [2, 3], "removed": [4], "profile": {"revision": 1},
             "syncToken": "synthetic-version"}
    results = iter([before, after, after, after])
    client = SimpleNamespace(base_url=httpx.URL("http://127.0.0.1:12345"))

    class Device:
        host = "offline"

        @contextmanager
        def reverse(self, port, address):
            assert port == 8000 and self.host == "offline"
            self.host = address
            try:
                yield
            finally:
                self.host = "offline"

        def run(self, *args, **kwargs):
            assert self.host == "offline"
            events.append(args)
            return "Success"

    device = Device()

    @contextmanager
    def recorder(upstream, *, recovery_flag):
        assert upstream == "127.0.0.1:12345" and recovery_flag
        yield "cut", ["receipt"]

    screen = SimpleNamespace(emulator=device, launch=lambda: None, close=lambda: None,
                             wait=lambda text, **_: events.append((device.host, text)))
    monkeypatch.setattr(upgrade, "Screen", lambda _: screen)
    monkeypatch.setattr(upgrade, "open_earlier_lesson", lambda _, number, details: events.append((number, details)))
    monkeypatch.setattr(upgrade, "record_settings", lambda _: None)
    monkeypatch.setattr(upgrade, "verify_installed", lambda dev, build: events.append((dev.host, build.version)))
    monkeypatch.setattr(upgrade, "verify_microphone_denied", lambda _: None)
    monkeypatch.setattr(upgrade, "sync", lambda _: (next(results), {}))
    monkeypatch.setattr(upgrade, "verify_recovered_change", lambda v, w, k: events.append((v, w, k)))
    monkeypatch.setattr(upgrade, "enter_key", lambda _, key, interrupted=False: events.append((device.host, interrupted)))
    monkeypatch.setattr(upgrade, "verify_cut", lambda observed, recovery: (observed, recovery))
    monkeypatch.setattr(upgrade, "_recorder", recorder)
    assert upgrade.exercise_recovery(device, client, "test-key", recovery, before, audit) == "synthetic-version"
    assert "synthetic-version" not in str(audit)
    assert events[:3] == [("install", "-r", str(recovery.path)), ("offline", 8), (1, "Glasses · 9s")]
    assert events.count(("offline", 8)) == 2
    assert events.count(("offline", "1 pending.")) == 2 and events.count(("cut", True)) == 1
    assert events.count(("shell", "am", "force-stop", upgrade.PACKAGE)) == 2
    assert events.count((str(client.base_url), False)) == 2
    assert events.count((before, after, "test-key")) == 3
    assert audit["recoveryReconnects"] == 2 and audit["pendingAfterRecoveryInstall"] == 1
    assert audit["recoveryCut"] == (["receipt"], True)
    assert audit["finalState"] == {"reports": 3, "flagged": 2, "deleted": 1, "profileRevision": 1,
                                   "pending": 0, "recoveryCursorAdvance": 1}


def test_rehearsal_report_keeps_the_failed_step_private_and_does_not_replace_evidence(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("EDULENS_LOCAL_RUN", raising=False)

    def fail(*args, audit, **kwargs):
        audit["stage"] = "restore-and-compare"
        raise KeyError("private-learner-id")

    monkeypatch.setattr(upgrade, "rehearse", fail)
    path = tmp_path / "failure.json"
    args = ["--previous-apk", "old", "--candidate-apk", "new", "--recovery-apk", "restore", "--report", str(path)]
    assert upgrade.main(args) == 1
    original = path.read_text()
    assert upgrade.json.loads(original)["stage"] == "restore-and-compare"
    assert upgrade.json.loads(original)["outcome"] == "failed"
    assert upgrade.main(args) == 1 and path.read_text() == original
    captured = capsys.readouterr()
    assert "private-learner-id" not in captured.out + captured.err + original
