"""Failed or interrupted history measurements must never look complete."""

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from scripts import android_checks, history_batch
from scripts import android_history as journal
from scripts import packaged_performance as ui
from scripts.android_package import Version
from tests.test_android_checks import END, status
from tests.test_verify_history import native_trial

SUITE = "PackagedHistoryPerformanceTest"
START = status("restoreAndScroll", 1, SUITE)
FINISH = status("restoreAndScroll", 0, SUITE)
FAILED = status("restoreAndScroll", -2, SUITE)
PRIVATE = "DO-NOT-EXPOSE-THIS-RECORD"


def marker(name):
    return f"INSTRUMENTATION_STATUS: historyFailure={name}\nINSTRUMENTATION_STATUS_CODE: 2\n"


@pytest.mark.parametrize("stage", sorted(history_batch.UI_FAILURES))
def test_instrumentation_markers_identify_a_failure_and_never_authorize_a_pass(stage):
    for end in (FINISH, FAILED):
        with pytest.raises(history_batch.HistoryFailure) as found:
            android_checks.check_results(START + marker(stage) + end + END, SUITE)
        assert found.value.stage == stage


@pytest.mark.parametrize("output", [
    marker("history-not-opened") + END, START + marker(PRIVATE) + FAILED + END,
    START + f"INSTRUMENTATION_STATUS: stack={PRIVATE}\n" + marker("browse-control") + FAILED + END,
    (START + FINISH + END).replace("restoreAndScroll", "someOtherTest"),
])
def test_unknown_or_malformed_signal_cannot_be_used_as_a_stage(output):
    with pytest.raises(RuntimeError) as found:
        android_checks.check_results(output, SUITE)
    assert not isinstance(found.value, history_batch.HistoryFailure)
    assert PRIVATE not in str(found.value)


def test_native_status_cannot_leak_a_stack_or_key():
    class Device:
        def run(self, *_args, **_kwargs):
            return f"INSTRUMENTATION_STATUS: stack={PRIVATE} special-key\nINSTRUMENTATION_STATUS_CODE: -2"

    with pytest.raises(RuntimeError) as failed:
        journal._instrument(Device(), journal.COLD, "special-key", 100)
    assert PRIVATE not in str(failed.value) and "special-key" not in str(failed.value)


@pytest.fixture(params=[ui, journal], ids=["packaged", "native"])
def measurement(request, tmp_path, monkeypatch):
    module = request.param
    apk = tmp_path / "test.apk"
    apk.write_bytes(b"observer")
    path = tmp_path / "result.json"
    args = ["--test-apk", str(apk), "--report", str(path), "--runs", "3"]
    if module is ui:
        release = tmp_path / "app.apk"
        release.write_bytes(b"release")
        args.extend(["--apk", str(release)])
        monkeypatch.setattr(ui, "packaged_version", lambda _: Version("1.4.0", 6))
    else:
        monkeypatch.setattr(journal, "installed_bytes", lambda *_: None)
    monkeypatch.setattr(module, "Emulator", object)
    monkeypatch.setattr(module, "measurement_environment", lambda _: {"emulator": {"renderer": "swiftshader"}})
    calls = []

    def install(run):
        def trial(_device, _work, size, *_args, **_kwargs):
            calls.append(size)
            checkpoint = json.loads(path.read_bytes())
            assert checkpoint["outcome"] == "incomplete" and "sizes" not in checkpoint
            assert checkpoint["trial"] == calls.count(size) and checkpoint["size"] == size
            run(len(calls))
            if module is ui:
                return {"firstReportMs": 501, "historyMs": 50, "frames": 120, "jankyFrames": 1,
                        "firstVisibleLessons": [size, size - 5, size - 10, size - 15],
                        "firstVisibleSeconds": [size, size - 5, size - 10, size - 15]}
            return native_trial(size, len(calls))

        monkeypatch.setattr(module, "trial" if module is ui else "run_trial", trial)

    return SimpleNamespace(module=module, calls=calls, path=path, apk=apk, install=install,
                           run=lambda: history_batch.run_command(lambda: module.main(args)))


@pytest.mark.parametrize("problem", ["marker", "adb", "keyboard", "environment"])
def test_preserves_validated_trials_across_sizes_without_success_or_raw_diagnostics(measurement, capsys, monkeypatch, problem):
    m = measurement

    def trigger(count):
        if count == 5:
            if problem == "marker":
                with history_batch.history_step("packaged-observation"):
                    android_checks.check_results(START + marker("history-not-opened") + FAILED + END, SUITE)
            if problem == "adb":
                raise subprocess.TimeoutExpired([PRIVATE], 1, output=PRIVATE)
            if problem == "keyboard":
                raise KeyboardInterrupt()
            monkeypatch.setattr(m.module, "measurement_environment", lambda _: {"emulator": {"renderer": "unknown"}})

    m.install(trigger)
    with pytest.raises(SystemExit) as stopped:
        m.run()
    assert stopped.value.code
    data = json.loads(m.path.read_bytes())
    assert data["outcome"] == "failed" and "sizes" not in data
    assert data["stage"] == {"marker": "history-not-opened", "environment": "environment"}.get(problem, "trial")
    assert (data.get("interrupted") is True) == (problem == "keyboard")
    assert m.calls == [100] * 3 + [1000] * 2 and data["size"] == 1000 and data["trial"] == 2
    assert {key: len(values) for key, values in data["partialTrials"].items()} == {"100": 3, "1000": 1}
    for key, trials in data["partialTrials"].items():
        for trial in trials:
            m.module.check_metrics(trial, int(key))
    capture = capsys.readouterr()
    assert not capture.out and PRIVATE not in capture.err + str(stopped.value) + m.path.read_text()


def test_finished_trials_with_a_changed_observer_are_not_a_complete_measurement(measurement):
    m = measurement
    m.install(lambda count: m.apk.write_bytes(b"rebuilt") if count == 9 else None)
    with pytest.raises(SystemExit):
        m.run()
    data = json.loads(m.path.read_text())
    assert data["stage"] == "final-check" and data["outcome"] == "failed" and "sizes" not in data
    assert len(m.calls) == sum(map(len, data["partialTrials"].values())) == 9
    assert not {"trial", "size"} & data.keys()


@pytest.mark.parametrize("link", [True, False])
def test_preserves_an_existing_report_before_starting_any_trial(measurement, link):
    m = measurement
    if link:
        m.path.symlink_to(m.apk)
    else:
        m.path.write_text("prior result")
    original = m.path.read_bytes()
    m.install(lambda _: pytest.fail("A device was used"))
    with pytest.raises(SystemExit, match="new history report"):
        m.run()
    assert m.path.read_bytes() == original and not m.calls


def test_does_not_replace_a_file_substituted_during_a_run(measurement):
    m = measurement

    def swap(_):
        m.path.unlink()
        m.path.symlink_to(m.apk)

    m.install(swap)
    with pytest.raises(SystemExit, match="new history report"):
        m.run()
    assert m.path.is_symlink() and m.apk.read_bytes() == b"observer" and m.calls == [100]


def test_unexpected_exit_leaves_last_finished_trial_and_no_success_marker(tmp_path):
    path = tmp_path / "killed.json"
    # End the isolated writer during its next checkpoint, before any cleanup.
    child = """
import os, sys
from pathlib import Path
from types import SimpleNamespace
from scripts import history_batch as batch
def trial(size):
    if progress.pop() == 2:
        batch.os.fsync = lambda _: os._exit(9)
    return {"frames": 80}
progress = [2, 1]
options = SimpleNamespace(size=100, runs=3, report=Path(sys.argv[1]))
with batch.history_batch(options, [100], "test", 1, list) as measure:
    measure({}, dict, trial)
"""
    result = subprocess.run([sys.executable, "-c", child, str(path)], check=False, capture_output=True, timeout=15)
    assert result.returncode == 9
    data = json.loads(path.read_text())
    assert data["outcome"] == "incomplete" and data["trial"] == 2 and "sizes" not in data
    assert data["partialTrials"] == {"100": [{"frames": 80}]}


def test_rejects_remote_adb_before_creating_a_device(measurement, monkeypatch):
    m = measurement
    monkeypatch.setenv("ADB_SERVER_SOCKET", "tcp:somewhere.invalid:5037")
    monkeypatch.setattr(m.module, "Emulator", lambda: pytest.fail("Must not contact an external device"))
    with pytest.raises(SystemExit):
        m.run()
    data = json.loads(m.path.read_text())
    assert data["stage"] == "setup" and data["outcome"] == "failed" and not data["partialTrials"]


@pytest.mark.parametrize("raw", [
    '{"frames":1,"frames":40}', '{"frames":null,"frames":80}', '{"timing":NaN}', '{"timing":1e999}',
    '["PRIVATE"]', "{" * 1500,
])
def test_rejects_ambiguous_device_measurements_without_echoing_them(raw):
    with pytest.raises(RuntimeError, match="^Invalid history metrics[.]$"):
        history_batch.read_metrics(raw)


@pytest.mark.parametrize("bad", [
    {"coldRestoreMs": 0}, {"reportCount": 100.0}, {"peakSampledPssKiB": 199}, {"memorySamples": True},
    {"baselinePssKiB": 200.1}, {"unchangedRequestBytes": 0}, {"oneReportResponseBytes": 237},
    {"unchangedLoopbackServerMs": float("nan")}, {"coldResponseBytes": 2**64}, {"successfulRetries": 2.0},
])
def test_invalid_counts_or_impossible_native_measurements_cannot_enter_the_comparison(bad):
    with pytest.raises(RuntimeError):
        journal.check_metrics(native_trial(100, 1) | bad, 100)
