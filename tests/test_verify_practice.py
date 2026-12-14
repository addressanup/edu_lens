"""The emulator result must be supported by both server lifetimes and the phone's observations."""

from contextlib import contextmanager, nullcontext
from types import SimpleNamespace

import pytest

from scripts import verify_practice as gate
from scripts.android_package import PHONE_PACKAGE

PRIVATE = "private-fixture-detail"


@pytest.mark.parametrize("damage", [
    None, "reply", "turns", "bad-health", "wrong-grade", "incomplete", "extra", "missing-correction", "other-record", "type",
    "no-return", "partial-return", "wrong-comparison", "wrong-return-type", "no-guided-review", "unexpected-return",
    "phone-overrode-metrics",
])
def test_rehearsal_requires_matching_local_telemetry_and_durable_independent_snapshots(monkeypatch, damage):
    device = object()
    sessions = []
    first, second = object(), object()
    saved = ({"flagged": ["synthetic"], "cursor": 2}, {"flagged": [], "cursor": 2})
    restored = {
        "missing-correction": ({"flagged": [], "cursor": 2}, saved[1]),
        "other-record": (saved[0], {"flagged": ["synthetic"], "cursor": 1}),
        "type": (saved[0], {"flagged": [], "cursor": 2.0}),
    }.get(damage, saved)
    stats = {"providerCalls": 0, "turns": 5 if damage == "turns" else 13,
             "operations": {"local": {"outcomes": {"success": 5 if damage == "reply" else 13}}}}

    @contextmanager
    def serve(workspace):
        sessions.append(workspace)
        with workspace.lock():
            yield SimpleNamespace(host="127.0.0.1:11223", clients=(first, second),
                                  telemetry=lambda: {PRIVATE: True} if damage == "bad-health" else stats,
                                  records=lambda: saved if len(sessions) == 1 else restored)

    def practice(target, package, keys, clients, *, on_step):
        assert target is device and package == PHONE_PACKAGE and clients == (first, second)
        assert sessions[0].keys == keys
        on_step(gate.PracticeStep.FIRST)
        observation = {k: v for k, v in gate.EXPECTED.items()
                       if k not in ("localReplies", "providerCalls", "serverRestartVerified")}
        if damage == "wrong-grade":
            observation["method"] = "misconception"
        if damage == "incomplete":
            del observation["answer"]
        if damage == "extra":
            observation["detail"] = PRIVATE
        if damage == "no-return":
            del observation["returnVisit"]
        if damage == "partial-return":
            observation["returnVisit"] = {"reviewedItem": 5}
        changes = {"wrong-comparison": {"comparison": "similar"}, "wrong-return-type": {"followUpItem": 6.0},
                   "no-guided-review": {"guidedReview": False}, "unexpected-return": {"freeText": PRIVATE}}
        if damage in changes:
            observation["returnVisit"] = observation["returnVisit"] | changes[damage]
        if damage == "phone-overrode-metrics":
            observation["localReplies"] = 13
        return observation

    monkeypatch.setattr(gate, "serve", serve)
    monkeypatch.setattr(gate, "pair", lambda *_: nullcontext())
    monkeypatch.setattr(gate.packaged_practice, "exercise", practice)
    progress = []
    if damage:
        with pytest.raises(RuntimeError) as caught:
            gate.rehearse(device, PHONE_PACKAGE, on_step=progress.append)
        assert PRIVATE not in str(caught.value)
        if damage in ("turns", "reply", "bad-health"):
            assert progress[-1] is gate.PracticeStep.TELEMETRY
        elif damage in ("missing-correction", "other-record", "type"):
            assert progress[-1] is gate.PracticeStep.RESTART
        else:
            assert progress[-1] is gate.PracticeStep.RESULT
    else:
        assert gate.rehearse(device, PHONE_PACKAGE, on_step=progress.append) == gate.EXPECTED
        step = gate.PracticeStep
        assert progress == [step.SETUP, step.FIRST, step.TELEMETRY, step.RESTART, step.RESULT]
        assert len(sessions) == 2 and sessions[0] == sessions[1] and sessions[0] is not sessions[1]
    assert not sessions[0].database.parent.exists()


@pytest.mark.parametrize("damage", [None, "adb", "apk"])
def test_individual_command_verifies_the_installed_package_and_does_not_echo_failures(tmp_path, monkeypatch, damage, capsys):
    apk = tmp_path / "fixture.apk"
    apk.write_bytes(b"test-only")
    seen = []
    device = object()
    monkeypatch.setattr(gate.packaged_app_smoke, "Emulator", lambda: device)
    monkeypatch.setattr(gate.packaged_app_smoke, "verify_apk", lambda _, phone_only: PHONE_PACKAGE if phone_only else None)
    monkeypatch.setattr(gate.packaged_app_smoke, "fresh_install", lambda *_: nullcontext())
    monkeypatch.setattr(gate, "installed_bytes", lambda d, p, digest: seen.append((d, p, digest)))

    def run(d, package):
        assert len(seen) == 1 and (d, package) == (device, PHONE_PACKAGE)
        if damage == "adb":
            raise RuntimeError(PRIVATE)
        if damage == "apk":
            apk.write_bytes(b"rebuilt")

    monkeypatch.setattr(gate, "rehearse", run)
    assert gate.main(["--apk", str(apk), "--phone-only"]) == int(bool(damage))
    assert len(seen) == (1 if damage == "adb" else 2) and seen[0] == seen[-1]
    out, err = capsys.readouterr()
    assert PRIVATE not in out + err
