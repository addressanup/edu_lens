import hashlib
import json
import sqlite3
from contextlib import closing
from http.client import HTTPConnection, IncompleteRead
from urllib.parse import urlencode
from uuid import UUID

import pytest

from scripts import android_history as history


def test_diagnostic_size_still_runs_each_trial_and_reports_its_own_range(monkeypatch, capsys, tmp_path):
    apk = tmp_path / "library.apk"
    apk.write_bytes(b"measured native test")
    expected = hashlib.sha256(apk.read_bytes()).hexdigest()
    observed = []
    configuration = {"androidApi": 35, "abi": "arm64-v8a"}
    monkeypatch.setattr(history, "Emulator", object)
    monkeypatch.setattr(history, "emulator_configuration", lambda device: configuration)
    monkeypatch.setattr(history, "installed_bytes", lambda device, package, digest: observed.append((package, digest)))

    times = iter([22, 11, 12])

    def trial(device, work, size, *, phase2_baseline):
        assert size == 2500 and not phase2_baseline
        assert work.is_dir()
        return {"coldRestoreMs": next(times), "interruptedResponses": 2, "successfulRetries": 2}

    monkeypatch.setattr(history, "run_trial", trial)
    monkeypatch.setattr(history.sys, "argv", ["android_history", "--size", "2500", "--test-apk", str(apk)])
    history.main()
    data = json.loads(capsys.readouterr().out)
    assert data["instrumentationSha256"] == expected and data["emulator"] == configuration
    assert observed == [(history.TEST_PACKAGE, expected)] * 6
    assert list(data["sizes"]) == ["2500"]
    assert data["sizes"]["2500"]["completedTrials"] == 3
    assert data["sizes"]["2500"]["interruptedResponses"] == data["sizes"]["2500"]["successfulRetries"] == 6
    assert data["sizes"]["2500"]["summary"]["coldRestoreMs"] == {"min": 11, "median": 12, "max": 22}


def test_real_loopback_recorder_cuts_only_the_two_expected_replies_and_retries(tmp_path):
    size = 100
    key = "synthetic-key-for-the-history-runner-unit-test-only"
    owner = hashlib.sha256(key.encode()).hexdigest()
    path = tmp_path / "history.sqlite3"
    history._seed(path, owner, size)
    environment = {"OPENAI_API_KEY": "", "EDULENS_REALTIME_MODEL": "", "PYTHON_DOTENV_DISABLED": "1",
                   "EDULENS_RECORD_DB": str(path), "EDULENS_RECORD_KEY_HASHES": owner}
    with history.local_server(**environment) as server, history._recorder(server) as (address, exchanges):
        def lesson(i):
            return history._lesson(i) | {"lessonId": str(UUID(int=i))}

        def sync(state=None, **changes):
            params = {"format": 4}
            if state is not None:
                params.update(since=state["cursor"], syncToken=state["syncToken"])
            with closing(HTTPConnection(address, timeout=10)) as connection:
                connection.request("POST", history.ENDPOINT + "?" + urlencode(params), json.dumps(changes),
                                   {"Content-Type": "application/json", "Authorization": "Bearer " + key})
                response = connection.getresponse()
                assert response.status == 200
                return json.loads(response.read())

        cold = sync()
        unchanged = sync(cold)
        one = sync(unchanged, entries=[lesson(size + 1)])
        changes = {"entries": [lesson(1), lesson(size + 2)], "removed": [str(UUID(int=2))], "flagged": [str(UUID(int=1))],
                   "profile": {"revision": 0, "stage": "High school", "goal": "Review later", "support": "Spoken only",
                               "language": "English", "mutationId": str(UUID(int=999))}}
        with pytest.raises(IncompleteRead):
            sync(one, **changes)
        resumed = sync(one, **changes)
        sync(resumed)
        flag = {"entries": [lesson(3)], "flagged": [str(UUID(int=3))]}
        with pytest.raises(IncompleteRead):
            sync(**flag)
        sync(**flag)
    assert history._check_wire(exchanges, size) == {"interruptedResponses": 2, "successfulRetries": 2}
    history._check_database(path, owner, size)
    assert exchanges[0]["responseBytes"] > exchanges[1]["responseBytes"]
    with closing(sqlite3.connect(path)) as db:
        saved = db.execute("SELECT data FROM preferences WHERE owner=?", (owner,)).fetchone()[0]
        for field, value in (("stage", "Middle school"), ("goal", "Practise on my own"),
                             ("support", "Show the model"), ("language", ""), ("revision", 0)):
            with db:
                db.execute("UPDATE preferences SET data=? WHERE owner=?", (json.dumps(json.loads(saved) | {field: value}), owner))
            with pytest.raises(RuntimeError, match="preference edit"):
                history._check_database(path, owner, size)
        with db:
            db.execute("UPDATE preferences SET data=? WHERE owner=?", (saved, owner))
            db.execute("DELETE FROM practice WHERE lesson_id=?", (str(UUID(int=size + 2)),))
    with pytest.raises(RuntimeError, match="final database"):
        history._check_database(path, owner, size)
    exchanges.pop()
    with pytest.raises(RuntimeError, match="sync sequence"):
        assert history._check_wire(exchanges, size) == {"interruptedResponses": 2, "successfulRetries": 2}


class FakeInstrumentation:
    def __init__(self, result, metrics):
        self.result = result
        self.metrics = metrics

    def run(self, *args, **_kwargs):
        return self.result if "instrument" in args else json.dumps(self.metrics)


def instrumentation_result(method, terminal="0"):
    return "\n".join(f"INSTRUMENTATION_STATUS: class={history.CLASS}\nINSTRUMENTATION_STATUS: test={method}\n"
                     f"INSTRUMENTATION_STATUS_CODE: {code}" for code in ("1", terminal)) + "\nINSTRUMENTATION_CODE: -1"


@pytest.mark.parametrize("result,values", [
    (instrumentation_result(history.COLD, "-3"), {name: 1 for name in history.METRICS[history.COLD]}),
    (instrumentation_result(history.RESTART), {name: 1 for name in history.METRICS[history.COLD]}),
    (instrumentation_result(history.COLD), {"coldRestoreMs": 8}),
    (instrumentation_result(history.COLD), {name: 0 for name in history.METRICS[history.COLD]}),
    (instrumentation_result(history.COLD), {name: float("nan") for name in history.METRICS[history.COLD]}),
])
def test_missing_skipped_or_invalid_native_measurements_fail(result, values):
    with pytest.raises(RuntimeError):
        history._instrument(FakeInstrumentation(result, values | {"size": 100}), history.COLD, "ephemeral", 100)


def test_instrumentation_requires_the_named_method_and_complete_metrics():
    values = {name: 1 for name in history.METRICS[history.COLD]} | {"oneReportSyncMs": 2, "oneReportIndexRebuilds": 0}
    fake = FakeInstrumentation(instrumentation_result(history.COLD), values | {"size": 100})
    assert history._instrument(fake, history.COLD, "ephemeral", 100) == values


def test_original_baseline_requires_its_own_complete_schema():
    values = {name: 1 for name in history.PHASE2_METRICS[history.COLD]}
    fake = FakeInstrumentation(instrumentation_result(history.COLD), values | {"size": 100})
    assert history._instrument(fake, history.COLD, "ephemeral", 100, phase2_baseline=True) == values
    with pytest.raises(RuntimeError, match="all measurements"):
        history._instrument(fake, history.COLD, "ephemeral", 100)


@pytest.mark.parametrize("bad", [
    {"oneReportIndexRebuilds": 1}, {"coldIndexRebuilds": 0}, {"coldIndexRebuilds": 1.5},
    {"oneReportSyncMs": 3}, {"coldCommitMs": 2}, {"oneReportApplyMs": 2}, {"oneReportIndexMs": 3},
])
def test_native_timing_boundaries_and_index_work(bad):
    values = {name: 1 for name in history.METRICS[history.COLD]} | {"oneReportSyncMs": 2, "oneReportIndexRebuilds": 0}
    fake = FakeInstrumentation(instrumentation_result(history.COLD), values | bad | {"size": 100})
    with pytest.raises(RuntimeError, match="timing boundaries"):
        history._instrument(fake, history.COLD, "ephemeral", 100)


SURFACE_FLINGER = ("dumpsys SurfaceFlinger | sed -n '/^[[:space:]]*GLES:/p'",)
SWIFTSHADER_GLES = ("GLES: Google (Google Inc. (Google)), Android Emulator OpenGL ES Translator "
                    "(ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (LLVM 10.0.0) (0x0000C0DE)), "
                    "SwiftShader driver-5.0.0)), OpenGL ES 3.1")
HOST_GLES = "GLES: Google (Apple), Android Emulator OpenGL ES Translator (Apple M3 Max), OpenGL ES 3.0 (4.1 Metal - 91.7)"


class EmulatorProperties:
    def __init__(self, overrides=None):
        self.values = {
            ("getprop", "ro.product.model"): "sdk_gphone64_arm64",
            ("getprop", "ro.build.version.sdk"): "35",
            ("getprop", "ro.product.cpu.abi"): "arm64-v8a",
            ("grep", "^MemTotal:", "/proc/meminfo"): "MemTotal:        2097152 kB",
            ("nproc",): "2",
            SURFACE_FLINGER: SWIFTSHADER_GLES,
            ("wm", "size"): "Physical size: 1080x2400\nOverride size: 720x1600",
            ("wm", "density"): "Physical density: 420",
            ("settings", "get", "system", "font_scale"): "1.3",
            ("settings", "get", "global", "window_animation_scale"): "0.5",
            ("settings", "get", "global", "transition_animation_scale"): "null",
            ("settings", "get", "global", "animator_duration_scale"): "1.0",
        } | (overrides or {})

    def run(self, shell, *args):
        assert shell == "shell"
        return self.values[args]


def test_device_configuration_records_effective_display_and_observed_comparison_conditions():
    data = history.emulator_configuration(EmulatorProperties())
    assert data == {"model": "sdk_gphone64_arm64", "androidApi": 35, "abi": "arm64-v8a", "onlineCpus": 2,
                    "memoryKiB": 2097152, "displayPixels": "720x1600", "densityDpi": 420, "renderer": "swiftshader",
                    "scales": {"font_scale": 1.3, "window_animation_scale": 0.5,
                               "transition_animation_scale": None, "animator_duration_scale": 1.0}}


@pytest.mark.parametrize(("gles", "expected"), [
    (HOST_GLES, "host-accelerated"),
    ("GLES: Google (Intel), Android Emulator OpenGL ES Translator (Mesa llvmpipe (LLVM 17.0)), OpenGL ES 3.1",
     "software-other"),
    ("GLES: Apple M3 Max, Android Emulator OpenGL ES Translator (unidentified), OpenGL ES 3.0", "unknown"),
    ("GLES: Google (Apple), ANGLE (Google, Vulkan emulator, vendor-private-name), OpenGL ES 3.1", "unknown"),
    (HOST_GLES + "\n" + SWIFTSHADER_GLES, "unknown"),
    ("", "unknown"),
])
def test_renderer_reports_only_the_backend_identified_by_surfaceflinger(gles, expected):
    data = history.emulator_configuration(EmulatorProperties({SURFACE_FLINGER: gles}))
    assert data["renderer"] == expected
    assert all(raw not in json.dumps(data) for raw in ["GLES:", "LLVM", "Apple M3", "vendor-private-name"])


def test_renderer_probe_does_not_expose_raw_android_diagnostics():
    class Unavailable:
        def run(self, *_):
            raise RuntimeError("adb failed with a private host and driver name")

    with pytest.raises(RuntimeError, match="^Could not read the emulator graphics configuration[.]$"):
        history._graphics_renderer(Unavailable())


@pytest.mark.parametrize(("command", "bad"), [
    (("getprop", "ro.product.model"), "malformed/model"), (("getprop", "ro.build.version.sdk"), ""),
    (("getprop", "ro.product.cpu.abi"), "unexpected"), (("nproc",), "0"),
    (("wm", "size"), "Physical size: 1080x2400\nOverride size: unavailable"),
    (("wm", "density"), "Physical density: 300\nOverride density: 320\nunknown"),
    (("grep", "^MemTotal:", "/proc/meminfo"), "MemTotal: 0 kB"),
    (("settings", "get", "global", "window_animation_scale"), "NaN"),
])
def test_missing_or_ambiguous_emulator_configuration_blocks_result(command, bad):
    with pytest.raises(RuntimeError, match="identify the emulator"):
        history.emulator_configuration(EmulatorProperties({command: bad}))


@pytest.mark.parametrize("failure", ["wrong-installed", "changed-apk", "changed-config"])
def test_failed_test_package_or_changed_configuration_writes_no_result(tmp_path, monkeypatch, capsys, failure):
    apk = tmp_path / "original.apk"
    apk.write_bytes(b"local ORIGINAL test APK")
    monkeypatch.setattr(history, "Emulator", object)
    config = [{"androidApi": 35, "abi": "x86_64", "font": scale} for scale in [1, 2 if failure == "changed-config" else 1]]
    monkeypatch.setattr(history, "emulator_configuration", lambda device: config.pop(0))
    ran = []

    def check(_, package, digest):
        assert package == history.TEST_PACKAGE and digest == hashlib.sha256(b"local ORIGINAL test APK").hexdigest()
        if failure == "wrong-installed":
            raise RuntimeError("wrong test APK")

    def trial(*_args, **_kwargs):
        ran.append(True)
        if failure == "changed-apk":
            apk.write_bytes(b"local REBUILT test APK")
        return {"interruptedResponses": 2, "successfulRetries": 2}

    monkeypatch.setattr(history, "installed_bytes", check)
    monkeypatch.setattr(history, "run_trial", trial)
    monkeypatch.setattr(history.sys, "argv", ["history", "--size", "100", "--runs", "1", "--test-apk", str(apk)])
    with pytest.raises((RuntimeError, ValueError)):
        history.main()
    assert ran == ([] if failure == "wrong-installed" else [True])
    assert capsys.readouterr().out == ""


def test_phase2_baseline_with_no_local_file_checks_documented_original_before_reset(monkeypatch, capsys):
    monkeypatch.setattr(history, "Emulator", EmulatorProperties)
    monkeypatch.setattr(history.sys, "argv", ["history", "--phase2-baseline", "--runs", "1", "--size", "100"])

    def check(_device, package, digest):
        assert package == history.TEST_PACKAGE and digest == history.PHASE2_SHA256
        raise RuntimeError("wrong historical binary")

    monkeypatch.setattr(history, "installed_bytes", check)
    with pytest.raises(RuntimeError, match="installed-before"):
        history.main()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("changed", ["revision", "dependencies", None])
def test_labeled_history_requires_same_source_and_locked_inputs_through_the_last_trial(
        monkeypatch, capsys, tmp_path, changed):
    apk = tmp_path / "synthetic.apk"
    apk.write_bytes(b"instrumentation")
    ids = iter(["a" * 40, ("b" if changed == "revision" else "a") * 40])
    locks = iter(["c" * 64, ("d" if changed == "dependencies" else "c") * 64])
    monkeypatch.setattr(history, "Emulator", EmulatorProperties)
    monkeypatch.setattr(history, "checkout", lambda: {"runner": "local", "runId": "1", "runAttempt": "1",
                                                      "workflowRevision": next(ids)})
    monkeypatch.setattr(history, "inputs", lambda _mobile: {"constraints.txt": next(locks)})
    monkeypatch.setattr(history, "installed_bytes", lambda *_: None)
    monkeypatch.setattr(history, "run_trial", lambda *a, **kw: {"interruptedResponses": 2, "successfulRetries": 2})
    monkeypatch.setattr(history.sys, "argv", ["history", "--size", "100", "--runs", "1", "--test-apk", str(apk)])
    if changed:
        with pytest.raises(RuntimeError, match="environment"):
            history.main()
        assert capsys.readouterr().out == ""
    else:
        history.main()
        result = json.loads(capsys.readouterr().out)
        assert (result["runner"], result["runId"], result["runAttempt"], result["workflowRevision"]) == ("local", "1", "1", "a" * 40)
        assert result["inputSha256"] == {"constraints.txt": "c" * 64}
