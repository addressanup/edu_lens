"""A passing report must refer to complete executions and unchanged build artifacts."""

import json
import subprocess
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import verification_report, verify_android, verify_fast
from scripts.android_package import InstalledApkError, installed_bytes

COMMON = ["PhoneSpeechTest", "LessonScoreContractTest", "DisplayedReportTest", "HistoryObservationTest", "HistoryFramesTest",
          "LearningRecordTest", "LearningRecordTest", "PhoneStandTest", "PhoneInterruptTest"]
DUAL = COMMON + ["CueDeliveryTest", "WearableLessonTest", "WearableLessonTest"]
PHONE = COMMON + ["PhoneOnlyScopeTest"]


@pytest.fixture(autouse=True)
def isolated_gate(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("EDULENS_LOCAL_RUN", raising=False)


@pytest.mark.parametrize("classes,phone_only,total", [(DUAL, False, 73), (PHONE, True, 54)])
def test_native_report_requires_exact_suite_passes(classes, phone_only, total):
    assert sum(verify_android.native_totals(classes, phone_only).values()) == total
    for i in range(len(classes)):
        with pytest.raises(RuntimeError):
            verify_android.native_totals(classes[:i] + classes[i + 1:], phone_only)
    for bad in ([], classes + [classes[-1]], DUAL if phone_only else PHONE):
        with pytest.raises(RuntimeError):
            verify_android.native_totals(bad, phone_only)


def test_installed_digest_requires_the_exact_path_and_no_second_result():
    base = "/data/app/~~one=/ai.edulens.student-x==/base.apk"
    digest = "0" * 64
    for received in (digest, f"{digest} /another/file", f"{digest} {base}\n{digest} {base}"):
        device = SimpleNamespace(run=lambda *args, received=received: f"package:{base}" if args[1] == "pm" else received)
        with pytest.raises(InstalledApkError):
            installed_bytes(device, "ai.edulens.student", digest)


def test_report_cannot_replace_an_earlier_result(tmp_path):
    result = tmp_path / "report"
    result.write_text("earlier evidence")
    assert verification_report.run_gate(result, "emulator", lambda _: pytest.fail("unexpected run")) == 1
    assert result.read_text() == "earlier evidence"


def test_changed_inputs_block_the_result(tmp_path, monkeypatch):
    fingerprints = iter([{"constraints.txt": "a"}, {"constraints.txt": "b"}])
    monkeypatch.setattr(verification_report, "inputs", lambda _: next(fingerprints))
    result = tmp_path / "report"
    assert verification_report.run_gate(result, "simulated", lambda _: None) == 1
    data = json.loads(result.read_text())
    assert data["outcome"] == "failed" and data["stage"] == "final-check"


@pytest.mark.parametrize("stage", ["pytest", "ruff", "typescript", "jest", "verify-counts"])
def test_failed_fast_stages_clear_credentials_and_remove_raw_results(monkeypatch, tmp_path, stage, capsys):
    result = tmp_path / "report"
    for key in ("OPENAI_API_KEY", "EDULENS_RECORD_DB", "EDULENS_RECORD_KEY_HASHES", "GITHUB_SHA"):
        monkeypatch.setenv(key, "secret-value")
    monkeypatch.setenv("EDULENS_REALTIME_MODEL", "gpt-realtime-2.1-mini")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k one_test")
    calls = []

    def run(command, *, cwd, env, check):
        nonlocal raw
        assert check and env["PYTHON_DOTENV_DISABLED"] == "1" and env["EXPO_NO_DOTENV"] == "1"
        assert env["EDULENS_REALTIME_MODEL"] == "gpt-realtime-2.1-mini"
        assert not any(env[k] for k in ("OPENAI_API_KEY", "EDULENS_RECORD_DB", "EDULENS_RECORD_KEY_HASHES", "PYTEST_ADDOPTS"))
        name = ("pytest", "ruff", "typescript", "jest")[len(calls)]
        calls.append(name)
        if name == "pytest":
            assert "tests/" in command
            raw = Path(command[-1].split("=", 1)[1])
            raw.write_text("secret-value")
        if name == stage:
            raise subprocess.CalledProcessError(1, command, stderr="secret-value")

    raw = None
    monkeypatch.setattr(verify_fast.subprocess, "run", run)
    assert verify_fast.main(["--report", str(result)]) == 1
    assert not raw.exists()
    data = json.loads(result.read_text())
    assert data["outcome"] == "failed" and data["stage"] == stage
    assert "secret-value" not in result.read_text() + str(capsys.readouterr())


@pytest.mark.parametrize(("phone_only", "failure"), [
    (False, None), (True, None), (True, "unexpected-suite"), (True, "speech"), (True, "history"), (True, "handoff"),
    (True, "missing-catalog"), (False, "wrong-counts"), (True, "practice-error"), (True, "practice-absent"), (True, "practice-partial"), (True, "practice-wrong-type"),
    (True, "practice-wrong-score"), (True, "practice-extra"), (True, "new-release"), (True, "new-tests"),
    (True, "notice-open"), (False, "notice-close"), (False, "bad-notice"),
    (False, "practice-private-label"),
    *((True, step.value) for step in verify_android.verify_practice.PracticeStep),
])
def test_android_gate_checks_both_packages_and_each_fresh_install(tmp_path, monkeypatch, phone_only, failure, capsys):
    gate = verify_android
    monkeypatch.setattr(gate, "MOBILE", tmp_path)
    package = gate.PHONE_PACKAGE if phone_only else gate.PACKAGE
    suites = PHONE if phone_only else DUAL
    device = SimpleNamespace(completed_suites=suites[:-1] if failure == "unexpected-suite" else suites,
                             run=lambda *args: "35" if args[-1].endswith("sdk") else "arm64-v8a")
    monkeypatch.setattr(gate.native, "Emulator", lambda: device)
    version = SimpleNamespace(name="1.4.0", code=6)
    monkeypatch.setattr(gate, "declared_version", lambda _: version)
    counts = {"missing-catalog": None, "wrong-counts": {"practiceTopics": 3}}.get(failure, gate.practice_asset_counts())
    monkeypatch.setattr(gate.native, "check_build", lambda *a, **kw: counts)
    monkeypatch.setattr(gate.native, "run_native", lambda *a, **kw: None)
    app, tests = (tmp_path / name for name in (gate.native.RELEASE_APK, gate.native.TEST_APK))
    for artifact in (app, tests):
        artifact.parent.mkdir(parents=True)
        artifact.write_bytes(b"initial")
    observed = []
    monkeypatch.setattr(gate, "installed_bytes", lambda dev, name, digest: observed.append(name))

    @contextmanager
    def clean_install(*args):
        observed.append("install")
        try:
            yield
        finally:
            observed.append("uninstall")

    def lesson(*args):
        assert args == (device, package)
        observed.append("lesson")
        if failure in ("notice-open", "notice-close", "bad-notice"):
            raise gate.packaged_app_smoke.NoticeFailure("secret-value" if failure == "bad-notice" else failure)
        return None if failure == "speech" else "unavailable-typed"

    def history(*args):
        assert args == (device, package)
        observed.append("history")
        if failure == "history":
            raise RuntimeError("adb failed: secret-value")
        return gate.HANDOFF if failure != "handoff" else gate.HANDOFF | {"firstRecordRestored": False}

    def practice(*args, on_step):
        assert args == (device, package)
        observed.append("practice")
        if failure == "practice-private-label":
            on_step("secret-value")
        for step in gate.verify_practice.PracticeStep:
            if step.value == failure:
                on_step(step)
                raise RuntimeError("adb failed: secret-value")
        expected = gate.verify_practice.EXPECTED
        if failure == "practice-error":
            raise RuntimeError("adb failed: secret-value")
        if failure in ("new-release", "new-tests"):
            (app if failure == "new-release" else tests).write_bytes(b"replaced")
        return {"practice-absent": None, "practice-partial": {"localReplies": 5},
                "practice-wrong-type": expected | {"providerCalls": False},
                "practice-wrong-score": expected | {"method": "review"},
                "practice-extra": expected | {"debug": "secret-value"}}.get(failure, expected)

    monkeypatch.setattr(gate.packaged_app_smoke, "fresh_install", clean_install)
    monkeypatch.setattr(gate.packaged_app_smoke, "rehearse", lesson)
    monkeypatch.setattr(gate.packaged_history, "rehearse", history)
    monkeypatch.setattr(gate.verify_practice, "rehearse", practice)
    result = tmp_path / "result.json"
    args = ["--skip-build", "--report", str(result)]
    assert gate.main(args + (["--phone-only"] if phone_only else [])) == int(failure is not None)
    data = json.loads(result.read_text())
    assert "secret-value" not in result.read_text() + str(capsys.readouterr())
    assert data["environment"] == "emulator" and not data["builtHere"]
    if failure:
        assert data["outcome"] == "failed"
        if failure in ("missing-catalog", "wrong-counts"):
            assert data["stage"] == "lint-and-install" and "practiceAssets" not in data and not observed
        elif failure.startswith("practice-"):
            stages = {step.value for step in gate.verify_practice.PracticeStep}
            assert data["stage"] == (failure if failure in stages else "practice")
            assert data["lesson"] == data["history"] == "passed"
            assert "practice" not in data and "practiceResult" not in data and observed[-1] == "uninstall"
        elif failure in ("notice-open", "notice-close", "bad-notice"):
            assert data["stage"] == ("lesson" if failure == "bad-notice" else failure)
            assert "lesson" not in data and "privacyNotice" not in data and observed[-1] == "uninstall"
        else:
            assert data["stage"] == {"history": "history", "handoff": "history", "speech": "lesson",
                                     "unexpected-suite": "native"}.get(failure, "final-check")
    else:
        assert data["practiceAssets"] == gate.practice_asset_counts()
        assert data["speech"] == "unavailable-typed"
        assert data["handoff"] == gate.HANDOFF and data["privacyNotice"] == "opened-and-closed"
        assert verification_report.same_json(data["practiceResult"], gate.verify_practice.EXPECTED)
        assert data["outcome"] == data["lesson"] == data["history"] == data["practice"] == "passed"
        assert observed == [gate.native.TEST_PACKAGE,
                            "install", package, "lesson", package, "uninstall",
                            "install", package, "history", package, "uninstall",
                            "install", package, "practice", package, "uninstall"]
