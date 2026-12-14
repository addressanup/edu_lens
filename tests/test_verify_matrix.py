"""A passed matrix must refer to complete jobs for one checkout and one attempt."""

import json
import subprocess
from itertools import product

import pytest

from scripts import verification_report as reporting
from scripts import verify_matrix as matrix

SHA = "a" * 40
IDENTITY = {"workflowRevision": SHA, "runner": "github-actions", "runId": "432", "runAttempt": "2"}


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    work = tmp_path / "checkout"
    work.mkdir()

    def git(*args):
        return subprocess.run(["git", *args], cwd=work, capture_output=True, check=True, text=True).stdout.strip()

    git("init", "-q")
    (work / "sample").write_text("committed")
    git("add", "sample")
    git("-c", "user.email=test@example.invalid", "-c", "user.name=Test", "commit", "--no-gpg-sign", "-qm", "Test")
    monkeypatch.setattr(reporting, "ROOT", work)
    monkeypatch.setattr(reporting, "inputs", lambda _: {})
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", git("rev-parse", "HEAD"))
    monkeypatch.setenv("GITHUB_RUN_ID", "432")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    return work


@pytest.mark.parametrize("change", ["untracked", "tracked", "after-start", "mismatch", "attempt"])
def test_rejects_unverified_revision(checkout, tmp_path, monkeypatch, change):
    if change == "mismatch":
        monkeypatch.setenv("GITHUB_SHA", SHA)
    elif change == "attempt":
        monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "private-value")
    elif change != "after-start":
        (checkout / ("sample" if change == "tracked" else "private-value")).write_text("dirty")

    def check(_):
        assert change == "after-start"
        (checkout / "sample").write_text("changed")

    path = tmp_path / "result.json"
    assert reporting.run_gate(path, "simulated", check) == 1
    assert json.loads(path.read_text())["stage"] == ("final-check" if change == "after-start" else "checkout")
    assert "private-value" not in path.read_text()


def test_local_checkpoint_is_distinct_from_an_actions_attempt(checkout, monkeypatch):
    hosted = reporting.checkout()
    assert hosted == IDENTITY | {"workflowRevision": hosted["workflowRevision"]}
    monkeypatch.delenv("GITHUB_ACTIONS")
    monkeypatch.setenv("GITHUB_SHA", SHA)
    monkeypatch.setenv("EDULENS_LOCAL_RUN", "1234")
    assert reporting.checkout() == hosted | {"runner": "local", "runId": "1234", "runAttempt": "1"}
    monkeypatch.delenv("EDULENS_LOCAL_RUN")
    assert reporting.checkout() == {}


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "checkout", lambda: IDENTITY)
    folder = tmp_path / "jobs"
    common = IDENTITY | {"format": 1, "stage": "complete", "outcome": "passed",
                         "inputSha256": reporting.inputs(reporting.ROOT / "mobile")}
    for python, model in product(matrix.PYTHONS, matrix.MODELS):
        path = folder / f"fast-{python}-{model}-2" / "fast.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(common | matrix.BASELINE | {
            "environment": "simulated", "model": model, "python": f"{python}.11"}))
    version = matrix.declared_version()
    for mode, package, apk, tests in [("companion", matrix.PACKAGE, "b", "c"), ("phone", matrix.PHONE_PACKAGE, "d", "e")]:
        path = folder / f"android-{mode}-2" / "android.json"
        path.parent.mkdir()
        path.write_text(json.dumps(common | {
            "environment": "emulator", "package": package, "builtHere": True, "abi": "x86_64", "androidApi": 35,
            "version": version.name, "versionCode": version.code, "lintWarnings": 0, "lintErrors": 0,
            "executions": matrix.expected_totals(mode == "phone"), "lesson": "passed", "history": "passed",
            "practice": "passed", "practiceResult": matrix.verify_practice.EXPECTED,
            "practiceAssets": matrix.practice_asset_counts(),
            "privacyNotice": "opened-and-closed", "handoff": matrix.HANDOFF,
            "speech": "denied-and-retried" if mode == "companion" else "unavailable-typed",
            "apkSha256": apk * 64, "instrumentationSha256": tests * 64,
        }))
    return folder


def check(jobs, passed=False):
    result = jobs.parent / "matrix.json"
    assert matrix.main([str(jobs), "--report", str(result)]) == int(not passed)
    assert "private-value" not in result.read_text()
    summary = json.loads(result.read_text())
    assert summary["outcome"] == ("passed" if passed else "failed")
    return summary


def test_only_expected_aggregate_fields_are_carried_forward(jobs):
    result = check(jobs, passed=True)
    assert result["fastJobs"] == 4 and result["testsPerJob"] == matrix.BASELINE
    assert result["android"][matrix.PACKAGE]["executions"] == 73
    assert result["android"][matrix.PHONE_PACKAGE]["executions"] == 54
    assert result["android"][matrix.PHONE_PACKAGE]["speech"] == "unavailable-typed"
    for app in result["android"].values():
        assert app["handoff"] == matrix.HANDOFF and app["privacyNotice"] == "opened-and-closed"
        assert app["practiceAssets"] == matrix.practice_asset_counts()
        assert reporting.same_json(app["practiceResult"], matrix.verify_practice.EXPECTED)


@pytest.mark.parametrize("change", ["missing", "extra", "old-attempt", "duplicate-field", "invalid", "empty", "oversized"])
def test_exact_artifact_set(jobs, change):
    path = jobs / "android-phone-2" / "android.json"
    if change == "missing":
        path.unlink()
    elif change == "extra":
        (jobs / "private-value").mkdir()
    elif change == "old-attempt":
        path.parent.rename(jobs / "android-phone-1")
    elif change == "duplicate-field":
        path.write_text('{"stage":"private-value",' + path.read_text()[1:])
    else:
        path.write_text({"invalid": "{", "empty": "[]", "oversized": path.read_text() + " " * 16384}[change])
    check(jobs)


@pytest.mark.parametrize("field,value", [
    ("runner", "local"), ("workflowRevision", "f" * 40), ("runId", "433"), ("runAttempt", "1"),
    ("outcome", "failed"), ("stage", "final-check"), ("inputSha256", {}), ("format", True),
    ("model", "gpt-realtime-2.1"), ("python", "3.12.11"), ("pytestTests", 1), ("pytestTests", 9999),
    ("jestTests", True), ("jestSuites", 0),
])
def test_fast_inputs_model_and_counts(jobs, field, value):
    path = jobs / "fast-3.11-gpt-realtime-2.1-mini-2" / "fast.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {field: value}))
    check(jobs)


@pytest.mark.parametrize("field,value", [
    ("environment", "simulated"), ("package", matrix.PACKAGE), ("versionCode", -1), ("builtHere", False),
    ("abi", "arm64-v8a"), ("androidApi", 34), ("apkSha256", "b" * 64), ("instrumentationSha256", "private-value"),
    ("executions", {}), ("speech", None), ("lintErrors", False), ("lintWarnings", 1), ("history", "failed"),
    ("privacyNotice", "missing"), ("handoff", None), ("handoff", matrix.HANDOFF | {"learners": 1}),
    ("handoff", matrix.HANDOFF | {"exportRemoved": 1}), ("handoff", matrix.HANDOFF | {"sharedLessonIdIsolated": False}),
    ("practiceAssets", None), ("practiceAssets", {"reportItems": 0, "practiceTopics": 0}),
    ("practiceAssets", matrix.practice_asset_counts() | {"answer": "private-value"}),
    ("practice", "failed"), ("practiceResult", None), ("practiceResult", {"typedTurns": 5}),
    ("practiceResult", matrix.verify_practice.EXPECTED | {"localReplies": 13.0}),
    ("practiceResult", {k: v for k, v in matrix.verify_practice.EXPECTED.items() if k != "returnVisit"}),
    ("practiceResult", matrix.verify_practice.EXPECTED | {"returnVisit": matrix.verify_practice.EXPECTED["returnVisit"]
                                                          | {"guidedReview": 1}}),
    ("practiceResult", matrix.verify_practice.EXPECTED | {"correctionIsolated": 1}),
    ("practiceResult", matrix.verify_practice.EXPECTED | {"providerCalls": False}),
    ("practiceResult", matrix.verify_practice.EXPECTED | {"serverRestartVerified": False}),
    ("practiceResult", matrix.verify_practice.EXPECTED | {"details": "private-value"}),
])
def test_android_identity_and_coverage(jobs, field, value):
    path = jobs / "android-phone-2" / "android.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {field: value}))
    check(jobs)


@pytest.mark.parametrize("mode", ["companion", "phone"])
@pytest.mark.parametrize("field", ["practice", "practiceResult", "practiceAssets"])
def test_each_android_job_requires_both_the_practice_stage_and_its_original_observation(jobs, mode, field):
    path = jobs / f"android-{mode}-2" / "android.json"
    job = json.loads(path.read_text())
    del job[field]
    path.write_text(json.dumps(job))
    assert check(jobs)["stage"] == f"android-{mode}"
