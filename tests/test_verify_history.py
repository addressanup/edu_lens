"""A history summary requires the original completed trials for the same companion and emulator settings."""

import hashlib
import json

import pytest

from scripts import android_history as journal
from scripts import packaged_performance as ui
from scripts import verification_report as reporting
from scripts import verify_android, verify_history
from scripts.verify_practice import EXPECTED


def native_trial(size, index):
    metrics = dict.fromkeys(journal.METRICS[journal.COLD] | journal.METRICS[journal.RESTART], 1)
    metrics.update(reportCount=size, coldRestoreMs=10 + index, firstNativeReportMs=11 + index,
                   oneReportSyncMs=2, oneReportIndexRebuilds=0, peakSampledPssKiB=400,
                   baselinePssKiB=200, interruptedResponses=2, successfulRetries=2)
    for operation, amount in (("cold", size * 360), ("unchanged", 237), ("oneReport", 611)):
        metrics.update({operation + "ResponseBytes": amount, operation + "RequestBytes": 64,
                        operation + "LoopbackServerMs": 1.5})
    return metrics


@pytest.fixture
def batch(tmp_path, monkeypatch):
    identity = {"runner": "local", "workflowRevision": "a" * 40, "runId": "421", "runAttempt": "1"}
    monkeypatch.setattr(reporting, "checkout", lambda: identity)
    common = identity | {"format": 1, "outcome": "passed", "stage": "complete", "environment": "emulator",
                         "inputSha256": reporting.inputs(reporting.ROOT / "mobile")}
    version = verify_history.declared_version()
    release = {"package": ui.PACKAGE, "version": version.name, "versionCode": version.code, "apkSha256": "b" * 64}
    abi = "arm64-v8a"
    build = {"abi": abi, "instrumentationSha256": "c" * 64}
    companion = common | release | build | {
        "builtHere": True, "androidApi": 35, "lintWarnings": 0, "lintErrors": 0,
        "practiceAssets": verify_android.practice_asset_counts(),
        "executions": verify_android.expected_totals(False), "speech": "unavailable-typed",
        "lesson": "passed", "history": "passed", "practice": "passed", "practiceResult": EXPECTED,
        "privacyNotice": "opened-and-closed", "handoff": verify_android.HANDOFF,
    }
    settings = {"renderer": "swiftshader", "androidApi": 35, "abi": abi, "model": "sdk_gphone64_arm64",
                "memoryKiB": 2022316, "densityDpi": 420, "displayPixels": "1080x2400", "onlineCpus": 2,
                "scales": {"font_scale": 1.0, "window_animation_scale": 1.0, "transition_animation_scale": 1.0,
                           "animator_duration_scale": None}}
    measurements = common | build | {"sdk": "35", "emulator": settings, "runsPerSize": 3,
                                     "requestedSizes": list(journal.SIZES)}
    native = measurements | {"measurementVersion": 2, "package": journal.TEST_PACKAGE, "sizes": {}}
    packaged = measurements | release | {"measurementVersion": 2, "sizes": {}}
    for size in journal.SIZES:
        native["sizes"][str(size)] = journal.summarize([native_trial(size, index) for index in range(3)])
        packaged["sizes"][str(size)] = ui.summarize([
            {"frames": 10 * (index + 1), "jankyFrames": 1, "historyMs": 10 + index, "firstReportMs": 29 + index,
             "firstVisibleLessons": [size, size - 4, size - 12, size - 19],
             "firstVisibleSeconds": [size, size - 4, size - 12, size - 19]} for index in range(3)])
    # Callers may choose the same filename for evidence in distinct directories.
    paths = {}
    for role, record in (("companion", companion), ("native", native), ("packaged", packaged)):
        path = tmp_path / role / "evidence.json"
        path.parent.mkdir()
        path.write_text(json.dumps(record))
        paths[role] = path
    return paths


def run(batch, capsys, *, passed=False):
    target = batch["companion"].parents[1] / "summary.json"
    args = [str(batch[role]) for role in ("companion", "native", "packaged")]
    assert verify_history.main(args + ["--report", str(target)]) == (0 if passed else 1)
    report = target.read_text()
    captured = capsys.readouterr()
    assert "PRIVATE-VALUE" not in report + captured.out + captured.err
    summary = json.loads(report)
    assert summary["outcome"] == ("passed" if passed else "failed")
    if not passed:
        assert "sizes" not in summary and "totals" not in summary
    return summary


def test_checks_all_trials_and_binds_the_output_to_each_original(batch, capsys):
    summary = run(batch, capsys, passed=True)
    assert summary["renderer"] == "swiftshader" and summary["stage"] == "complete"
    assert summary["environment"] == "emulator-history" and set(summary["sizes"]) == {"100", "1000", "2500"}
    assert summary["runsPerSize"] == 3
    assert summary["sizes"]["1000"]["native"]["coldRestoreMs"] == {"min": 10, "median": 11, "max": 12}
    assert summary["sizes"]["2500"]["packaged"]["historyMs"] == {"min": 10, "median": 11, "max": 12}
    assert summary["totals"] == {"interruptedResponses": 18, "successfulRetries": 18, "verifiedSwipes": 27,
                                 "frames": 180, "jankyFrames": 9, "jankyPercent": 5.0}
    assert summary["evidenceSha256"] == {
        name: hashlib.sha256(batch[role].read_bytes()).hexdigest()
        for name, role in (("companion", "companion"), ("nativeHistory", "native"), ("packagedHistory", "packaged"))
    }
    assert "trials" not in json.dumps(summary)


def test_verifies_files_written_by_both_benchmark_commands(batch, tmp_path, monkeypatch, capsys):
    # Exercise both real command parsers, APK observers, checkpoint writers and the verifier.
    original = json.loads(batch["native"].read_text())
    metadata = {key: original[key] for key in ("runner", "workflowRevision", "runId", "runAttempt", "inputSha256",
                                               "environment", "emulator", "sdk", "abi")}
    metadata["emulator"]["model"] = "PRIVATE-VALUE"
    for module in (journal, ui):
        monkeypatch.setattr(module, "Emulator", object)
        monkeypatch.setattr(module, "require_local_adb", lambda: None)
        monkeypatch.setattr(module, "measurement_environment", lambda _: metadata)
    monkeypatch.setattr(journal, "installed_bytes", lambda *_: None)
    monkeypatch.setattr(journal, "run_trial", lambda _device, _path, size, **_options: native_trial(size, 0))
    monkeypatch.setattr(ui, "packaged_version", lambda _: verify_history.declared_version())
    monkeypatch.setattr(ui, "trial", lambda _device, _apk, size, *_digests: {
        "frames": 91, "jankyFrames": 0, "firstReportMs": 88, "historyMs": 33,
        "firstVisibleLessons": [size, size - 6, size - 12, size - 18],
        "firstVisibleSeconds": [size, size - 6, size - 12, size - 18]})
    release, test_apk = tmp_path / "release.apk", tmp_path / "observer.apk"
    release.write_bytes(b"synthetic release")
    test_apk.write_bytes(b"synthetic instrumentation")
    companion = json.loads(batch["companion"].read_text())
    companion.update(apkSha256=hashlib.sha256(release.read_bytes()).hexdigest(),
                     instrumentationSha256=hashlib.sha256(test_apk.read_bytes()).hexdigest())
    batch["companion"].write_text(json.dumps(companion))
    options = ["--runs", "4", "--test-apk", str(test_apk)]
    for role in ("native", "packaged"):
        batch[role] = tmp_path / f"new-{role}.json"
    journal.main([*options, "--report", str(batch["native"])])
    ui.main([*options, "--apk", str(release), "--report", str(batch["packaged"])])
    summary = run(batch, capsys, passed=True)
    assert summary["runsPerSize"] == 4 and summary["totals"]["verifiedSwipes"] == 36
    assert summary["totals"]["jankyPercent"] == 0


@pytest.mark.parametrize("role,field,value", [
    ("companion", "outcome", "failed"), ("companion", "builtHere", False), ("companion", "package", "phone"),
    ("companion", "practiceAssets", {}), ("companion", "executions", {}), ("native", "stage", "final-check"), ("packaged", "outcome", "failed"),
    ("native", "instrumentationSha256", "d" * 64), ("packaged", "apkSha256", "d" * 64),
    ("native", "runner", "github-actions"), ("native", "runId", "422"), ("packaged", "runAttempt", "2"),
    ("native", "workflowRevision", "b" * 40), ("packaged", "inputSha256", {}),
    ("native", "requestedSizes", [100, 1000]), ("packaged", "requestedSizes", [100.0, 1000, 2500]),
    ("native", "measurementVersion", 1), ("packaged", "measurementVersion", True),
    ("packaged", "measurementVersion", 1),
    ("native", "runsPerSize", 2), ("packaged", "runsPerSize", 3.0), ("packaged", "runsPerSize", 4),
    ("packaged", "abi", "x86_64"), ("native", "sdk", "36"), ("native", "extra", "PRIVATE-VALUE"),
])
def test_blocks_partial_mislabeled_or_mismatched_evidence(batch, capsys, role, field, value):
    path = batch[role]
    path.write_text(json.dumps(json.loads(path.read_text()) | {field: value}))
    run(batch, capsys)


@pytest.mark.parametrize("role,field,value", [
    ("native", "renderer", "unknown"), ("packaged", "renderer", "host-accelerated"), ("native", "renderer", []),
    ("native", "androidApi", 35.0), ("native", "abi", "x86_64"), ("native", "onlineCpus", True),
    ("both", "densityDpi", 0), ("both", "displayPixels", "PRIVATE-VALUE"), ("both", "model", None),
    ("both", "scales", {}), ("packaged", "memoryKiB", 1999999),
])
def test_checks_each_emulator_setting_and_its_type(batch, capsys, role, field, value):
    for source in ("native", "packaged") if role == "both" else (role,):
        path = batch[source]
        data = json.loads(path.read_text())
        data["emulator"][field] = value
        path.write_text(json.dumps(data))
    run(batch, capsys)


@pytest.mark.parametrize("role,damage", [
    ("native", "missing-size"), ("packaged", "extra-size"), ("native", "swapped-sizes"), ("packaged", "swapped-sizes"),
    ("native", "missing-trial"), ("packaged", "missing-trial"), ("native", "empty-trial"),
    ("packaged", "empty-trial"), ("native", "changed-counter"), ("packaged", "changed-counter"),
    ("native", "changed-range"), ("packaged", "changed-range"), ("packaged", "changed-frame-rate"),
    ("native", "invalid-trial"), ("packaged", "invalid-trial"), ("native", "missing-metric"),
    ("packaged", "swapped-records"), ("packaged", "missing-durations"),
])
def test_recomputes_counts_ranges_and_weighted_frame_rate_from_valid_trials(batch, capsys, role, damage):
    path = batch[role]
    data = json.loads(path.read_text())
    sizes = data["sizes"]
    group = sizes["100"]
    trials = group["trials"]
    if damage == "missing-size":
        del sizes["2500"]
    elif damage == "extra-size":
        sizes["2000"] = group
    elif damage == "swapped-sizes":
        sizes["1000"], sizes["2500"] = sizes["2500"], sizes["1000"]
    elif damage == "missing-trial":
        trials.pop()
        sizes["100"] = (ui if role == "packaged" else journal).summarize(trials)
    elif damage == "empty-trial":
        trials[0] = None
    elif damage == "changed-counter":
        group["verifiedSwipes" if role == "packaged" else "successfulRetries"] = True
    elif damage == "changed-range":
        group["summary"]["historyMs" if role == "packaged" else "coldRestoreMs"]["median"] += 0.001
    elif damage == "changed-frame-rate":
        group["jankyPercent"] = 6.11  # The unweighted mean of the trial percentages.
    elif damage == "missing-metric":
        del trials[0]["unchangedResponseBytes"]
    elif damage == "swapped-records":
        trials[0]["firstVisibleSeconds"][0] -= 1
        sizes["100"] = ui.summarize(trials)
    elif damage == "missing-durations":
        del trials[0]["firstVisibleSeconds"]
        sizes["100"] = ui.summarize(trials)
    elif role == "packaged":
        trials[0]["firstVisibleLessons"] = [100, 98, 98, 50]
        sizes["100"] = ui.summarize(trials)
    else:
        trials[0]["successfulRetries"] = 1
        sizes["100"] = journal.summarize(trials)
    path.write_text(json.dumps(data))
    run(batch, capsys)


def test_missing_clean_run_identity_fails_before_reading_reports(batch, capsys, monkeypatch):
    monkeypatch.setattr(reporting, "checkout", dict)
    assert run(batch, capsys)["stage"] == "companion"


@pytest.mark.parametrize("damage", ["duplicate-field", "not-finite", "symlink", "missing-file"])
def test_rejects_ambiguous_json_and_unavailable_originals(batch, capsys, damage):
    path = batch["native"]
    if damage == "duplicate-field":
        path.write_text('{"runId":"PRIVATE-VALUE",' + path.read_text()[1:])
    elif damage == "not-finite":
        path.write_text(path.read_text().replace('"coldRestoreMs": 10', '"coldRestoreMs": NaN', 1))
    elif damage == "symlink":
        original = path.rename(path.with_suffix(".original"))
        path.symlink_to(original)
    else:
        path.unlink()
    run(batch, capsys)
