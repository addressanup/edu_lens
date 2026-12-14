"""The device evidence command must make only scoped reads and reject incomplete evidence."""

import hashlib
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from scripts import android_device_check as check
from scripts import compare_device_trials, device_protocol
from scripts.android_package import PACKAGE, PHONE_PACKAGE, Version

SERIAL = "PRIVATE_TEST_DEVICE"
BASE = "/data/app/~~private-token/ai.edulens.student-private/base.apk"
APK = Path("/private/operator/candidate.apk")
PIN = "a" * 64
DIGEST = "b" * 64
VERSION = Version("1.2.3", 7)


class Android:
    def __init__(self):
        self.calls = []
        self.package = PACKAGE
        self.properties = {
            "sys.boot_completed": "1",
            "ro.kernel.qemu": "",
            "ro.boot.qemu": "0",
            "ro.hardware": "fixture_board",
            "ro.product.model": "Fixture Phone",
            "ro.build.version.sdk": "29",
            "ro.product.cpu.abi": "arm64-v8a",
        }
        self.result = {
            "state": "device",
            "transport": "usb:336592896X",
            "users": "1",
            "paths": f"package:{BASE}",
            "checksum": f"{DIGEST}  {BASE}",
            "version": "    versionCode=7 minSdk=29 targetSdk=36\n    versionName=1.2.3",
            "battery": "  present: true\n  status: 3\n  level: 90\n  scale: 100\n  temperature: 280",
            "memory": f"** MEMINFO in pid 4051 [{self.package}] **\n    TOTAL:   45000     TOTAL SWAP PSS:     5",
            "graphics": self.graphics(100, 20),
        }
        self.on_sleep = lambda: self.result.update(
            graphics=self.graphics(110, 22),
            battery="  present: true\n  status: 3\n  level: 89\n  scale: 100\n  temperature: 310",
            memory=f"** MEMINFO in pid 4051 [{self.package}] **\n    TOTAL PSS:   47000     TOTAL RSS:    60000",
        )
        self.now = 0

    def graphics(self, frames, janky, epoch=73000001, pid=4051):
        return (f"** Graphics info for pid {pid} [{self.package}] **\n"
                f"Stats since: {epoch}ns\nTotal frames rendered: {frames}\nJanky frames: {janky} (20.00%)")

    def sign(self, apk, expected, *, glasses):
        self.calls.append("verify")
        assert (apk, expected, glasses) == (APK, PIN, True)
        return PIN, VERSION, DIGEST

    def run(self, command, *, timeout, capture_output, check):
        assert command[:3] == ["/fixture/adb", "-s", SERIAL]
        assert timeout == 30 and capture_output and not check
        args = command[3:]
        accepted = {
            ("get-state",): "state",
            ("get-devpath",): "transport",
            ("shell", "pm", "path", "--user", "current", self.package): "paths",
            ("shell", "sha256sum", BASE): "checksum",
            ("shell", "pm list users | grep -cE '^[[:space:]]*UserInfo[{][0-9]+:'"): "users",
        }
        key = accepted.get(tuple(args))
        if args[:2] == ["shell", "getprop"]:
            assert len(args) == 3
            self.calls.append(args[2])
            value = self.properties[args[2]]
        else:
            if key is None:
                assert len(args) == 2 and args[0] == "shell"
                commands = {
                    f"dumpsys package {self.package}": "version",
                    "dumpsys battery": "battery",
                    f"dumpsys meminfo -s {self.package}": "memory",
                    f"dumpsys gfxinfo {self.package}": "graphics",
                }
                dump, grep = args[1].split(" | grep -E ")
                assert grep.startswith("'") and grep.endswith("'")
                key = commands[dump]
            self.calls.append(key)
            value = self.result[key]
        if isinstance(value, Exception):
            raise value
        return SimpleNamespace(returncode=0, stdout=value.encode(), stderr=b"")

    def sleep(self, seconds):
        self.calls.append("sleep")
        self.now += seconds
        self.on_sleep()


@pytest.fixture
def android(monkeypatch):
    android = Android()
    monkeypatch.setattr(check, "check_distribution", android.sign)
    monkeypatch.setattr(check.shutil, "which", lambda _: "/fixture/adb")
    monkeypatch.setattr(check.subprocess, "run", android.run)
    monkeypatch.setattr(check.time, "sleep", android.sleep)
    monkeypatch.setattr(check.time, "monotonic", lambda: android.now)
    return android


def observe():
    return check.observe(APK, SERIAL, PIN, 30)


def test_success_restates_build_identity_and_excludes_device_identifiers(android):
    started_after = datetime.now(UTC).timestamp() - 0.001
    report = observe()
    capture_id, stamp = report.pop("captureId"), report.pop("startedUtc")
    assert UUID(capture_id).version == 4 and str(UUID(capture_id)) == capture_id
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", stamp)
    assert started_after <= datetime.fromisoformat(stamp).timestamp() <= datetime.now(UTC).timestamp()
    assert android.calls[0] == "verify"
    assert android.calls.count("checksum") == android.calls.count("version") == 2
    assert report == {
        "format": 2, "scope": "dual-mode-distribution", "package": PACKAGE,
        "device": {"model": "Fixture Phone", "androidApi": 29, "abi": "arm64-v8a"},
        "apkSha256": DIGEST, "signerSha256": PIN, "versionName": VERSION.name, "versionCode": VERSION.code,
        "requestedSeconds": 30, "elapsedSeconds": 30,
        "before": {"batteryPercent": 90, "batteryTemperatureC": 28, "batteryStatus": "discharging", "appPssKiB": 45000},
        "after": {"batteryPercent": 89, "batteryTemperatureC": 31, "batteryStatus": "discharging", "appPssKiB": 47000},
        "renderedFrames": 10, "jankyFrames": 2, "jankyPercent": 20,
        "sampleCount": 7, "peakAppPssKiB": 47000,
    }
    for private_value in (SERIAL, BASE, str(APK), "4051", "73000001", "usb:"):
        assert private_value not in json.dumps(report)


@pytest.mark.parametrize(("seconds", "samples"), [(1, 2), (5, 2), (6, 3), (11, 4), (300, 61), (301, 61), (86400, 61)])
def test_sample_budget_and_elapsed_window(android, seconds, samples):
    report = check.observe(APK, SERIAL, PIN, seconds)
    assert report["sampleCount"] == samples
    assert android.calls.count("memory") == android.calls.count("graphics") == samples
    assert report["elapsedSeconds"] == seconds


def test_capture_id_distinguishes_repeated_readings_in_same_second(android):
    assert observe()["captureId"] != observe()["captureId"]


def test_intermediate_memory_peak_survives_return_to_baseline(android):
    def change_memory():
        pss = 112000 if android.now == 15 else 45000
        android.result["memory"] = f"** MEMINFO in pid 4051 [{PACKAGE}] **\n   TOTAL PSS:   {pss}"
    android.on_sleep = change_memory
    report = observe()
    assert report["before"]["appPssKiB"] == report["after"]["appPssKiB"] == 45000
    assert report["peakAppPssKiB"] == 112000


@pytest.mark.parametrize(("frames", "janky", "epoch", "pid"), [
    (120, 22, 73000001, 4051),  # Final counters individually exceed the start but regress after this reading.
    (101, 22, 73000001, 4051),  # A single new frame cannot add two janky frames.
    (101, 20, 73000000, 4051),
    (101, 20, 73000001, 4052),
])
def test_bad_intermediate_samples_are_detected_even_if_the_endpoints_agree(android, frames, janky, epoch, pid):
    def change_counters():
        if android.now == 15:
            android.result["graphics"] = android.graphics(frames, janky, epoch, pid)
            android.result["memory"] = f"** MEMINFO in pid {pid} [{PACKAGE}] **\n TOTAL PSS: 45000"
        elif android.now >= 20:
            android.result["graphics"] = android.graphics(110, 22)
            android.result["memory"] = f"** MEMINFO in pid 4051 [{PACKAGE}] **\n TOTAL PSS: 45000"
    android.on_sleep = change_counters
    with pytest.raises(check.DeviceError):
        observe()
    assert android.now in (15, 20)


def test_slow_reads_skip_missed_samples_and_still_take_an_endpoint(android, monkeypatch):
    sample = check._sample
    starts = []
    def read(phone):
        starts.append(android.now)
        result = sample(phone)
        if len(starts) == 2:
            android.now += 11
        return result
    monkeypatch.setattr(check, "_sample", read)
    report = observe()
    assert starts == [0, 5, 20, 25, 30]
    assert report["sampleCount"] == len(starts) and report["elapsedSeconds"] == 30


def test_standby_does_not_fabricate_a_frame_percentage(android):
    android.on_sleep = lambda: None
    report = observe()
    assert report["renderedFrames"] == report["jankyFrames"] == 0
    assert report["jankyPercent"] is None


def test_local_failure_hides_sdk_output_and_never_contacts_phone(android, monkeypatch, capsys):
    def error(*args, **kwargs):
        raise ValueError(f"sensitive diagnostic {SERIAL} {APK}")
    monkeypatch.setattr(check, "check_distribution", error)
    assert check.main([str(APK), "--serial", SERIAL, "--expected-sha256", PIN]) == 1
    output = capsys.readouterr()
    assert not output.out and "local glasses distribution" in output.err
    assert "sensitive" not in output.err and SERIAL not in output.err and str(APK) not in output.err
    assert android.calls == []


@pytest.mark.parametrize(("serial", "seconds"), [("emulator-5554", 30), ("127.0.0.1:5555", 30), ("", 30),
                                                ("x; command", 30), (SERIAL, 0), (SERIAL, 86401)])
def test_invalid_target_or_interval_fails_before_verification(android, serial, seconds):
    with pytest.raises(check.DeviceError):
        check.observe(APK, serial, PIN, seconds)
    assert not android.calls


@pytest.mark.parametrize(("key", "value"), [
    ("state", "offline"), ("state", "unauthorized"), ("transport", "local:fixture"), ("transport", ""), ("users", "2"), ("users", ""), ("transport", "usb:unknown"),
    ("sys.boot_completed", "0"), ("ro.kernel.qemu", "1"), ("ro.boot.qemu", "unexpected"),
    ("ro.hardware", "ranchu"), ("ro.hardware", ""), ("ro.product.model", SERIAL),
    ("ro.product.model", "sdk_gphone64_arm64"), ("ro.build.version.sdk", "28"), ("ro.product.cpu.abi", "unknown"),
])
def test_requires_a_recognized_booted_usb_phone(android, key, value):
    (android.result if key in android.result else android.properties)[key] = value
    with pytest.raises(check.DeviceError):
        observe()
    assert "paths" not in android.calls


@pytest.mark.parametrize("value", ["", f"package:{BASE}\npackage:/data/app/split.apk",
                                  "package:/data/app/escaped;secret/base.apk", "package:/data/app/../../private/base.apk"])
def test_ambiguous_missing_and_invalid_apk_paths_stop_before_hash(android, value):
    android.result["paths"] = value
    with pytest.raises(check.DeviceError, match="standalone"):
        observe()
    assert "checksum" not in android.calls


@pytest.mark.parametrize(("key", "value"), [
    ("checksum", f"{PIN}  {BASE}"), ("version", "versionName=1.2.3\nversionCode=8"),
    ("version", "versionName=9.8.7\nversionCode=7"), ("version", "versionName=1.2.3\nversionCode=7\nversionCode=7"),
    ("battery", "level: 90\nscale: 100\nstatus: 3"), ("battery", "UPDATES STOPPED\nlevel: 90\nscale: 100\nstatus: 3\ntemperature: 300"),
    ("battery", "present: true\nlevel: 105\nscale: 100\nstatus: 3\ntemperature: 310"),
    ("battery", "present: false\nlevel: 100\nscale: 100\nstatus: 5\ntemperature: 310"),
    ("memory", f"** MEMINFO in pid 2 [other] **\n** MEMINFO in pid 4051 [{PACKAGE}] **\n TOTAL PSS: 5"),
    ("graphics", f"** Graphics info for pid 4051 [{PACKAGE}] **\n** Graphics info for pid 4052 [other] **\nStats since: 5ns\nTotal frames rendered: 2\nJanky frames: 1"),
    ("memory", "** private unsupported format **"), ("graphics", "private unsupported format"),
])
def test_missing_changed_or_untrustworthy_evidence_fails_in_both_samples(android, key, value):
    android.on_sleep = lambda: android.result.update({key: value})
    with pytest.raises(check.DeviceError):
        observe()
    android.result[key] = value
    android.calls.clear()
    with pytest.raises(check.DeviceError):
        observe()
    assert "sleep" not in android.calls


@pytest.mark.parametrize(("frames", "janky", "epoch", "pid"), [
    (110, 22, 73000005, 4051), (110, 22, 73000001, 4052),
    (90, 20, 73000001, 4051), (110, 19, 73000001, 4051), (101, 23, 73000001, 4051),
])
def test_restarted_or_inconsistent_counters_refuse_a_delta(android, frames, janky, epoch, pid):
    android.on_sleep = lambda: android.result.update(graphics=android.graphics(frames, janky, epoch, pid))
    with pytest.raises(check.DeviceError):
        observe()


def test_unreadable_phone_never_echoes_command_or_diagnostics(android, capsys):
    android.result["state"] = subprocess.TimeoutExpired(f"private command {SERIAL}", 30, output=b"private user details")
    assert check.main([str(APK), "--serial", SERIAL, "--expected-sha256", PIN]) == 1
    output = capsys.readouterr()
    assert not output.out and "readable diagnostic" in output.err
    assert "private" not in output.err and SERIAL not in output.err


def test_argument_errors_do_not_echo_unrecognized_inputs(android, capsys):
    with pytest.raises(SystemExit) as result:
        check.main([str(APK), "--serial", SERIAL, "--expected-sha256", PIN, "--seconds", SERIAL])
    assert result.value.code == 2
    assert SERIAL not in capsys.readouterr().err
    assert android.calls == []


@pytest.fixture
def local_phone(android, monkeypatch, tmp_path):
    apk = tmp_path / "phone.apk"
    apk.write_bytes(b"synthetic phone rehearsal")
    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
    android.package = PHONE_PACKAGE
    android.result["checksum"] = f"{digest}  {BASE}"
    android.result["memory"] = android.result["memory"].replace(f"[{PACKAGE}]", f"[{PHONE_PACKAGE}]")
    android.result["graphics"] = android.graphics(100, 20)
    state = SimpleNamespace(apk=apk, digest=digest, signer_status=0, version=VERSION, change_while_reading=False)

    def run(command, **kwargs):
        if command[0] == "/fixture/apksigner":
            android.calls.append("apk signature")
            assert command == ["/fixture/apksigner", "verify", str(apk)]
            assert kwargs == {"timeout": 60, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "check": False}
            return SimpleNamespace(returncode=state.signer_status)
        return android.run(command, **kwargs)

    def read_package(candidate, *, package):
        assert candidate == apk and package == PHONE_PACKAGE
        android.calls.append("apk package")
        if state.change_while_reading:
            apk.write_bytes(b"new apk")
        return state.version

    monkeypatch.setattr(check, "sdk_tool", lambda name: f"/fixture/{name}")
    monkeypatch.setattr(check, "declared_version", lambda: VERSION)
    monkeypatch.setattr(check, "packaged_version", read_package)
    monkeypatch.setattr(check, "verify_build_contents", lambda path: android.calls.append("catalog"))
    monkeypatch.setattr(check.subprocess, "run", run)
    return state


def test_phone_only_cli_binds_local_signature_scope_bytes_and_installed_package(android, local_phone, capsys):
    assert check.main([str(local_phone.apk), "--serial", SERIAL, "--phone-only"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["scope"] == "phone-only-local" and report["package"] == PHONE_PACKAGE
    assert report["apkSha256"] == local_phone.digest and report["signerSha256"] is None
    assert report["renderedFrames"] == 10
    assert android.calls[:4] == ["apk signature", "apk package", "catalog", "state"]
    assert android.calls.count("checksum") == android.calls.count("version") == 2
    assert "verify" not in android.calls


@pytest.mark.parametrize("fault", ["unsigned", "stale source", "changed bytes", "invalid manifest", "unexpected curriculum"])
def test_local_candidate_rejected_before_adb(android, local_phone, monkeypatch, fault):
    if fault == "unsigned":
        local_phone.signer_status = 1
    elif fault == "stale source":
        local_phone.version = Version("1.2.2", 6)
    elif fault == "changed bytes":
        local_phone.change_while_reading = True
    else:
        def reject(*args, **kwargs):
            raise ValueError(f"private resource {SERIAL}")
        monkeypatch.setattr(check, "verify_build_contents" if fault == "unexpected curriculum" else "packaged_version", reject)
    with pytest.raises(check.DeviceError) as error:
        check.observe(local_phone.apk, SERIAL, None, 30, phone_only=True)
    assert "state" not in android.calls and SERIAL not in str(error.value)


@pytest.mark.parametrize("fault", ["wrong package", "different installed APK", "updated during trial", "new profile"])
def test_both_ends_of_phone_observation_measure_only_matching_install(android, local_phone, fault):
    if fault == "wrong package":
        android.result["memory"] = android.result["memory"].replace(PHONE_PACKAGE, PACKAGE)
    elif fault == "different installed APK":
        android.result["checksum"] = f"{DIGEST}  {BASE}"
    elif fault == "new profile":
        android.on_sleep = lambda: android.result.update(users="2")
    else:
        android.on_sleep = lambda: android.result.update(checksum=f"{DIGEST}  {BASE}")
    with pytest.raises(check.DeviceError):
        check.observe(local_phone.apk, SERIAL, None, 1, phone_only=True)


@pytest.mark.parametrize("options", [[], ["--phone"], ["--phone-only", "--expected-sha256", PIN]])
def test_modes_require_exactly_one_local_or_release_identity(android, options):
    with pytest.raises(SystemExit) as result:
        check.main([str(APK), "--serial", SERIAL, *options])
    assert result.value.code == 2 and android.calls == []


@pytest.mark.parametrize(("pin", "phone_only"), [(PIN, True), ("", True), (None, False), ("", False)])
def test_library_cannot_skip_or_misapply_release_pin(android, pin, phone_only):
    with pytest.raises(check.DeviceError):
        check.observe(APK, SERIAL, pin, 30, phone_only=phone_only)
    assert android.calls == []


@pytest.fixture
def trial_protocol(monkeypatch):
    details = {"mode": "phone", "task": "interruption", "seconds": 30, "repetitions": 3, "protocolSha256": DIGEST}
    def load(path):
        assert path == Path("private/protocol.json")
        return details.copy()
    monkeypatch.setattr(device_protocol, "load_protocol", load)
    return details


@pytest.mark.parametrize("mode", ["phone", "glasses"])
def test_distribution_capture_attaches_a_verified_protocol(android, trial_protocol, capsys, mode):
    trial_protocol["mode"] = mode
    revision = "c" * 40
    args = [str(APK), "--serial", SERIAL, "--expected-sha256", PIN,
            "--protocol", "private/protocol.json", "--server-revision", revision]
    assert check.main(args) == 0
    output = capsys.readouterr()
    assert json.loads(output.out)["trial"] == {**trial_protocol, "serverRevision": revision}
    assert "private" not in output.out and not output.err


def test_phone_only_capture_accepts_phone_mode(local_phone, trial_protocol):
    report = check.observe(local_phone.apk, SERIAL, None, 30, phone_only=True,
                           protocol=Path("private/protocol.json"), server_revision="c" * 40)
    assert report["trial"]["mode"] == "phone" and report["scope"] == "phone-only-local"


def test_trial_binds_the_exact_private_protocol_without_repeating_its_notes(android, tmp_path, capsys):
    path = tmp_path / "private-protocol.json"
    data = {"mode": "phone", "task": "interruption", "seconds": 30, "repetitions": 3,
            "setup": "Private synthetic notes", "maxPeakAppPssKiB": 57000, "maxJankyPercent": 5}
    path.write_text(json.dumps(data), encoding="utf-8")
    args = [str(APK), "--serial", SERIAL, "--expected-sha256", PIN,
            "--protocol", str(path), "--server-revision", "c" * 40]
    assert check.main(args) == 0
    output = capsys.readouterr()
    assert json.loads(output.out)["trial"] == {
        "mode": "phone", "task": "interruption", "seconds": 30, "repetitions": 3,
        "protocolSha256": hashlib.sha256(path.read_bytes()).hexdigest(), "serverRevision": "c" * 40,
    }
    assert data["setup"] not in output.out and str(path) not in output.out


def test_two_builds_can_be_compared_from_six_protocol_capture_outputs(android, local_phone, monkeypatch, tmp_path, capsys):
    protocol = tmp_path / "protocol.json"
    setup = "Private fictional worksheet and bench setup"
    protocol.write_text(json.dumps({"mode": "phone", "task": "interruption", "seconds": 30, "repetitions": 3,
                                    "setup": setup, "maxPeakAppPssKiB": 49000, "maxJankyPercent": 20}), encoding="utf-8")
    clock = SimpleNamespace(now=lambda tz: datetime.fromtimestamp(1_700_000_000 + android.now, tz))
    monkeypatch.setattr(check, "datetime", clock)
    capture_ids = set()
    digests = {}
    for name, starting_pss in [("baseline", 50000), ("candidate", 45000)]:
        folder = tmp_path / name
        folder.mkdir()
        local_phone.apk.write_bytes(f"Synthetic phone APK {name}".encode())
        digests[name] = hashlib.sha256(local_phone.apk.read_bytes()).hexdigest()
        android.result["checksum"] = f"{digests[name]}  {BASE}"
        for index in range(3):
            android.result.update(graphics=android.graphics(100, 20),
                                  memory=f"** MEMINFO in pid 4051 [{PHONE_PACKAGE}] **\n TOTAL PSS: {starting_pss}")
            assert check.main([str(local_phone.apk), "--serial", SERIAL, "--phone-only",
                               "--protocol", str(protocol), "--server-revision", "c" * 40]) == 0
            capture = capsys.readouterr()
            assert not capture.err
            (folder / f"{index}.json").write_text(capture.out, encoding="utf-8")
            capture_ids.add(json.loads(capture.out)["captureId"])
    assert len(capture_ids) == 6
    assert compare_device_trials.main(["--protocol", str(protocol), "--baseline", str(tmp_path / "baseline"),
                                       "--candidate", str(tmp_path / "candidate")]) == 0
    output = capsys.readouterr()
    summary = json.loads(output.out)
    assert not output.err and summary["candidateBudget"] == "within"
    assert summary["protocolSha256"] == hashlib.sha256(protocol.read_bytes()).hexdigest()
    assert summary["medianPeakChangeKiB"] == -3000
    for name, digest in digests.items():
        batch = summary[name]
        assert batch["apkSha256"] == digest and batch["runs"] == 3
        assert batch["renderedFrames"] == 30 and batch["jankyFrames"] == 6
        assert batch["sampleCount"] == {"min": 7, "median": 7, "max": 7}
    assert summary["baseline"]["budgetMisses"] == {"memory": 3, "frames": 0}
    assert summary["candidate"]["budgetMisses"] == {"memory": 0, "frames": 0}
    for private_value in (SERIAL, BASE, str(tmp_path), setup, *capture_ids):
        assert private_value not in output.out


@pytest.mark.parametrize(("mode", "phone_only", "seconds"), [("glasses", True, 30), ("phone", False, 29)])
def test_trial_refuses_incompatible_mode_or_duration_before_verification(android, trial_protocol, mode, phone_only, seconds):
    trial_protocol["mode"] = mode
    with pytest.raises(check.DeviceError):
        check.observe(APK, SERIAL, PIN, seconds, phone_only=phone_only,
                      protocol=Path("private/protocol.json"), server_revision="c" * 40)
    assert not android.calls


@pytest.mark.parametrize("options", [
    ["--protocol", "private/protocol.json"], ["--server-revision", "c" * 40],
    ["--protocol", "private/protocol.json", "--server-revision", "private"],
    ["--protocol", "private/protocol.json", "--server-revision", "C" * 40],
    ["--protocol", "private/protocol.json", "--server-revision", "c" * 39],
])
def test_cli_rejects_missing_or_incorrect_trial_identity_before_reading_the_protocol(android, monkeypatch, capsys, options):
    monkeypatch.setattr(device_protocol, "load_protocol", lambda _: pytest.fail("unexpected protocol read"))
    assert check.main([str(APK), "--serial", SERIAL, "--expected-sha256", PIN, *options]) == 1
    output = capsys.readouterr()
    assert not android.calls and not output.out and "private" not in output.err


@pytest.mark.parametrize("error", [ValueError("private file contents"), OSError("private file path")])
def test_invalid_protocol_never_echoes_file_data_or_contacts_the_phone(android, monkeypatch, capsys, error):
    def invalid(path):
        raise error
    monkeypatch.setattr(device_protocol, "load_protocol", invalid)
    assert check.main([str(APK), "--serial", SERIAL, "--expected-sha256", PIN,
                       "--protocol", "private/protocol.json", "--server-revision", "c" * 40]) == 1
    output = capsys.readouterr()
    assert not android.calls and not output.out and "private" not in output.err and "protocol" in output.err
