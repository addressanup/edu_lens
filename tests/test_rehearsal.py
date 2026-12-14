"""Exercise the private adult launcher with synthetic job files, a substitute for ADB and real local records."""

import json
import signal
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from scripts import pilot, rehearsal, rehearsal_workspace
from scripts.android_package import PHONE_PACKAGE
from scripts.rehearsal_workspace import KEYS
from tests.test_pilot_evidence import builds  # noqa: F401 -- fixtures for six jobs and two APKs
from tests.test_verify_matrix import jobs as matrix_jobs  # noqa: F401

PRIVATE = "private-fake-serial"
BASE = "/data/app/ai.edulens/base.apk"


class Device:
    def __init__(self, candidate):
        self.serial = PRIVATE
        self.path = "usb:20-1.4"
        self.emulated = False
        self.digest = candidate["apkSha256"]
        self.code = candidate["versionCode"]
        self.target = None
        self.pairs = self.cleanups = self.hashes = 0
        self.on_hash = lambda: None

    def run(self, *args):
        if args == ("reverse", "--list"):
            return f"UsbFfs tcp:8000 {self.target}" if self.target else ""
        if args[:2] == ("reverse", "--no-rebind"):
            assert args[2] == "tcp:8000" and not self.target
            self.target = args[3]
            self.pairs += 1
            return ""
        if args == ("reverse", "--remove", "tcp:8000"):
            assert self.target
            self.target = None
            self.cleanups += 1
            return ""
        if args == ("shell", "sha256sum", BASE):
            self.hashes += 1
            self.on_hash()
            return f"{self.digest}  {BASE}"
        # No install, uninstallation, permission grants, launch, or clearing of any package.
        return {
            ("get-state",): "device", ("get-devpath",): self.path,
            ("shell", "getprop", "sys.boot_completed"): "1",
            ("shell", "getprop", "ro.kernel.qemu"): "1" if self.emulated else "0",
            ("shell", "getprop", "ro.boot.qemu"): "",
            ("shell", "pm", "list", "packages", "--show-versioncode", "--user", "current", "ai.edulens.student"):
                f"package:{PHONE_PACKAGE} versionCode:{self.code}",
            ("shell", "pm", "path", "--user", "current", PHONE_PACKAGE): "package:" + BASE,
        }[args]


@pytest.fixture
def plan(tmp_path, builds, monkeypatch):  # noqa: F811
    jobs, apks = builds
    for variable in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS"):
        monkeypatch.delenv(variable, raising=False)
    packet, directory = tmp_path / "packet", tmp_path / PRIVATE
    common = ["--jobs", str(jobs), "--apk", str(apks["phone-only"])]
    assert pilot.main(["prepare", str(packet), *common, "--app", "phone-only", "--mode", "phone",
                       "--accessibility", "standard", "--model", "local-practice"]) == 0
    candidate = json.loads((packet / "candidate.json").read_bytes())
    phone = Device(candidate)

    def select(serial, package):
        assert serial == phone.serial and package == PHONE_PACKAGE
        return phone

    monkeypatch.setattr(rehearsal, "Phone", select)
    # Run the monitor once and then end the session, without waiting on an actual operator.
    def event():
        polls = iter([False, True])
        return SimpleNamespace(is_set=lambda: False, wait=lambda _seconds: next(polls))

    monkeypatch.setattr(rehearsal, "Event", event)
    return SimpleNamespace(packet=packet, jobs=jobs, directory=directory, phone=phone, apk=apks["phone-only"],
                           candidate=candidate, args=[str(packet), str(directory), *common, "--serial", PRIVATE])


def test_start_resume_use_same_records_and_leave_worksheets_and_phone_alone(plan, capsys):
    original = {f: f.read_bytes() for f in plan.packet.iterdir()}
    assert rehearsal.main(["start", *plan.args]) == 0
    keys = (plan.directory / KEYS).read_text().splitlines()
    assert len(keys) == 2 and keys[0] != keys[1]
    assert rehearsal.main(["start", *plan.args]) == 1
    assert rehearsal.main(["resume", *plan.args, "--observations", str(plan.packet / "observations.json")]) == 0
    assert (plan.directory / KEYS).read_text().splitlines() == keys
    assert plan.phone.pairs == plan.phone.cleanups == 2 and plan.phone.hashes == 5
    assert not plan.phone.target and {f: f.read_bytes() for f in plan.packet.iterdir()} == original
    out, err = capsys.readouterr()
    assert out.count("Connected for adult rehearsal") == out.count("Disconnected.") == 2
    assert all(text not in out + err for text in (*keys, PRIVATE, plan.candidate["apkSha256"], str(plan.packet)))


@pytest.mark.parametrize("issue", [
    "missing", "occupied", "wrong-installed", "wrong-code", "network", "remote-adb", "address", "wireless-serial",
    "false-emulator", "damaged-jobs", "changed-apk", "wrong-packet", "damaged-form", "changed-html",
    "bad-draft", "foreign-draft", "stopped", "stop-draft", "wrong-route", "wrong-audio", "failed-preparation",
    "live", "inside-root", "inside-jobs", "inside-packet",
])
def test_reject_before_starting_server_or_modifying_device(plan, tmp_path, monkeypatch, capsys, issue):
    command, args = "start", plan.args.copy()
    form = pilot.blank(plan.candidate)
    draft = tmp_path / "draft.json"
    if issue == "missing":
        command = "resume"
    elif issue == "occupied":
        plan.phone.target = "tcp:8030"
    elif issue == "wrong-installed":
        plan.phone.digest = "0" * 64
    elif issue == "wrong-code":
        plan.phone.code += 1
    elif issue == "network":
        plan.phone.path = "unknown"
    elif issue in ("remote-adb", "address"):
        monkeypatch.setenv("ADB_SERVER_SOCKET" if issue == "remote-adb" else "ANDROID_ADB_SERVER_ADDRESS", PRIVATE)
        monkeypatch.setattr(rehearsal, "Phone", lambda *_: pytest.fail("Unexpected Android call"))
    elif issue == "wireless-serial":
        args[-1] = "192.0.2.1:5555"
    elif issue == "false-emulator":
        args[-1] = plan.phone.serial = "emulator-5554"
    elif issue == "damaged-jobs":
        next(plan.jobs.glob("*/android.json")).write_text(PRIVATE)
    elif issue == "changed-apk":
        plan.apk.write_bytes(b"replacement")
    elif issue in ("wrong-packet", "live"):
        candidate = plan.candidate.copy()
        if issue == "wrong-packet":
            candidate["verificationSha256"] = "b" * 64
        else:
            candidate["model"] = "gpt-realtime-2.1"
        (plan.packet / "candidate.json").write_text(json.dumps(candidate))
    elif issue == "damaged-form":
        (plan.packet / "observations.json").write_text(PRIVATE)
    elif issue == "changed-html":
        (plan.packet / "observer.html").write_text(PRIVATE)
    elif issue in ("bad-draft", "foreign-draft", "stopped", "stop-draft", "wrong-route", "wrong-audio", "failed-preparation"):
        if issue == "foreign-draft":
            form["candidateSha256"] = "4" * 64
        elif issue in ("stopped", "stop-draft"):
            form["visits"][1]["checks"]["captureStopped"] = False
        elif issue == "wrong-route":
            form["connection"] = "local-network"
        elif issue == "wrong-audio":
            form["audioRoute"] = "glasses"
        elif issue == "failed-preparation":
            form["preparation"]["isolatedRecords"] = False
        if issue == "stopped":
            draft = plan.packet / "observations.json"
        else:
            args += ["--observations", str(draft)]
        draft.write_text(PRIVATE if issue == "bad-draft" else json.dumps(form))
    elif issue == "inside-root":
        monkeypatch.setattr(rehearsal, "ROOT", tmp_path)
    else:
        args[1] = str((plan.jobs if issue == "inside-jobs" else plan.packet) / PRIVATE)
    monkeypatch.setattr(rehearsal, "serve", lambda *_: pytest.fail("Do not start a server"))
    assert rehearsal.main([command, *args]) == 1
    out, err = capsys.readouterr()
    assert not out and err and PRIVATE not in err and str(tmp_path) not in err
    assert not list(tmp_path.rglob(KEYS)) and not plan.phone.pairs and not plan.phone.cleanups
    if issue in ("stopped", "stop-draft"):
        assert "stop was recorded" in err


@pytest.mark.parametrize("issue", ["changed-installed", "changed-source", "replacement"])
def test_recheck_during_setup_and_while_connected(plan, monkeypatch, issue, capsys):
    def change():
        if plan.phone.hashes == 2:
            if issue == "changed-installed":
                plan.phone.digest = PRIVATE
            if issue == "changed-source":
                (plan.packet / "candidate.json").write_text(PRIVATE)

    plan.phone.on_hash = change
    if issue == "replacement":
        def replace(_device):
            plan.phone.target = "tcp:8097"
            return plan.phone.target

        monkeypatch.setattr(rehearsal, "forwarded_to", replace)
    assert rehearsal.main(["start", *plan.args]) == 1
    assert plan.phone.target == ("tcp:8097" if issue == "replacement" else None)
    assert plan.phone.pairs == int(issue == "replacement") and not plan.phone.cleanups
    out, err = capsys.readouterr()
    assert PRIVATE not in out + err


@pytest.fixture
def offline(plan, monkeypatch):
    """Keep the real lock, workspace and forwarding logic, using a loopback test double for the server."""
    @contextmanager
    def serve(workspace):
        with workspace.lock():
            yield SimpleNamespace(host="127.0.0.1:31272", telemetry=lambda: None)

    monkeypatch.setattr(rehearsal, "serve", serve)
    return plan


def write_stop(path, candidate):
    draft = pilot.blank(candidate)
    draft["visits"][1]["checks"]["captureStopped"] = False
    path.write_text(json.dumps(draft))


def stop_command(plan):
    return ["stop", str(plan.packet), str(plan.directory)]


def test_explicit_stop_succeeds_offline_and_reaches_the_decision(offline, capsys, monkeypatch):
    plan = offline
    assert rehearsal.main(["start", *plan.args]) == 0
    keys = (plan.directory / KEYS).read_text().splitlines()
    original = {f: f.read_bytes() for f in plan.packet.iterdir()}
    monkeypatch.setattr(rehearsal, "Phone", lambda *_: pytest.fail("No device access after a stop"))
    monkeypatch.setenv("ADB_SERVER_SOCKET", "unavailable")
    plan.apk.unlink()
    for _ in range(2):
        assert rehearsal.main(stop_command(plan)) == 0
    assert {f: f.read_bytes() for f in plan.packet.iterdir()} == original
    assert rehearsal.main(["resume", *plan.args]) == 1
    out, err = capsys.readouterr()
    assert "Stop saved" in out and "stop was recorded" in err
    assert all(secret not in out + err for secret in (*keys, PRIVATE, str(plan.directory)))
    assert pilot.main(["check", str(plan.packet), "--jobs", str(plan.jobs), "--apk", str(plan.apk),
                       "--workspace", str(plan.directory)]) == 2
    report = capsys.readouterr().out
    assert json.loads(report)["decision"] == pilot.STOP
    assert all(secret not in report for secret in (*keys, PRIVATE, str(plan.directory)))


@pytest.mark.parametrize("source", ["packet", "earlier-draft", "last-draft", "damaged-row"])
def test_saved_stop_survives_missing_inputs_and_a_later_blank_draft(offline, tmp_path, monkeypatch, capsys, source):
    plan = offline
    assert rehearsal.main(["start", *plan.args]) == 0
    original, earlier, latest = plan.packet / "observations.json", tmp_path / "first.json", tmp_path / "last.json"
    clean = original.read_bytes()
    stopped = {"packet": original, "last-draft": latest}.get(source, earlier)
    latest.write_bytes(clean)
    write_stop(stopped, plan.candidate)
    if source == "damaged-row":
        data = json.loads(stopped.read_bytes())
        data["visits"][0] = PRIVATE
        stopped.write_text(json.dumps(data))
    plan.apk.unlink()
    monkeypatch.setattr(rehearsal, "Phone", lambda *_: pytest.fail("No device access after a stop"))
    assert rehearsal.main(["resume", *plan.args, "--observations", str(earlier),
                           "--observations", str(latest)]) == 1
    original.write_bytes(clean)
    assert rehearsal_workspace.stopped(plan.directory, plan.candidate)
    assert rehearsal.main(["resume", *plan.args, "--observations", str(original)]) == 1
    assert rehearsal.main(["resume", *plan.args]) == 1
    out, err = capsys.readouterr()
    assert err.count("stop was recorded") == 3
    assert PRIVATE not in out + err


@pytest.mark.parametrize("bad_identity", ["rehearsalId", "candidateSha256", "packet", "missing"])
def test_unrelated_stop_never_closes_another_workspace(offline, tmp_path, capsys, bad_identity):
    plan = offline
    rehearsal_workspace.create(plan.directory, plan.candidate)
    if bad_identity in ("packet", "missing"):
        candidate = plan.packet / "candidate.json"
        original = candidate.read_bytes()
        if bad_identity == "missing":
            candidate.unlink()
        else:
            candidate.write_text(json.dumps(plan.candidate | {"rehearsalId": "a" * 32}))
        assert rehearsal.main(stop_command(plan)) == 1
        assert "Do not resume" in capsys.readouterr().err
        candidate.write_bytes(original)
    else:
        other = tmp_path / "another.json"
        write_stop(other, plan.candidate)
        draft = json.loads(other.read_bytes())
        draft[bad_identity] = PRIVATE
        other.write_text(json.dumps(draft))
        assert rehearsal.main(["resume", *plan.args, "--observations", str(other)]) == 1
    assert not rehearsal_workspace.stopped(plan.directory, plan.candidate)
    assert not plan.phone.pairs
    assert rehearsal.main(["resume", *plan.args]) == 0
    out, err = capsys.readouterr()
    assert PRIVATE not in out + err


@pytest.mark.parametrize("issue", ["routes", "silent", "before-preparation", "broken-draft"])
def test_check_every_download_before_launch_including_the_earliest(offline, tmp_path, issue, capsys):
    plan = offline
    earlier, latest = tmp_path / "first.json", tmp_path / "last.json"
    first, last = pilot.blank(plan.candidate), pilot.blank(plan.candidate)
    if issue == "routes":
        first["audioRoute"], last["audioRoute"] = "headphones", "speaker"
    elif issue == "silent":
        first["audioRoute"] = "silent"
        first["visits"][0]["checks"]["speechCompleted"] = True
    elif issue == "before-preparation":
        first["visits"][0]["observedAt"] = "2020-02-09T00:00:00Z"
    earlier.write_text(json.dumps(first) if issue != "broken-draft" else PRIVATE)
    latest.write_text(json.dumps(last))
    assert rehearsal.main(["start", *plan.args, "--observations", str(earlier),
                           "--observations", str(latest)]) == 1
    assert not plan.directory.exists() and not plan.phone.hashes
    out, err = capsys.readouterr()
    assert err and not out and PRIVATE not in err


def test_monitor_checks_local_files_more_often_than_device_health(offline, monkeypatch):
    plan = offline
    rehearsal_workspace.create(plan.directory, plan.candidate)
    args = SimpleNamespace(packet=plan.packet, directory=plan.directory, observations=[])
    checks, health = [], []
    ticks = iter(range(1, 9))

    def tick(interval):
        assert interval == 1
        checks.append(next(ticks))
        return checks[-1] == 8

    monkeypatch.setattr(rehearsal, "time", SimpleNamespace(monotonic=lambda: checks[-1]))
    session = SimpleNamespace(telemetry=lambda: health.append(checks[-1]))
    plan.phone.target = "tcp:8041"
    rehearsal.monitor(args, plan.candidate, SimpleNamespace(wait=tick), plan.phone, plan.phone.target, session)
    assert health == [1, 6]
    assert checks[-1] == 8


@pytest.mark.parametrize("change", ["command", "packet", "earlier-draft", "interrupt", "unreadable", "other-target"])
def test_stop_during_session_disconnects_only_its_own_device_link(offline, tmp_path, monkeypatch, change, capsys):
    plan = offline
    packet_form = plan.packet / "observations.json"
    earlier, latest = tmp_path / "first.json", tmp_path / "last.json"
    for path in (earlier, latest):
        path.write_bytes(packet_form.read_bytes())

    notified = False

    def notify(interval):
        nonlocal notified
        assert not notified
        notified = True
        assert interval <= 1 and plan.phone.target and plan.phone.pairs == 1
        if change in ("command", "other-target"):
            assert rehearsal.main(stop_command(plan)) == 0
            if change == "other-target":
                plan.phone.target = "tcp:8097"
        elif change == "unreadable":
            earlier.unlink()
        else:
            write_stop(packet_form if change == "packet" else earlier, plan.candidate)
        return change == "interrupt"

    monkeypatch.setattr(rehearsal, "Event", lambda: SimpleNamespace(is_set=lambda: False, wait=notify))
    assert rehearsal.main(["start", *plan.args, "--observations", str(earlier),
                           "--observations", str(latest)]) == 1
    assert rehearsal_workspace.stopped(plan.directory, plan.candidate) == (change != "unreadable")
    assert plan.phone.target == ("tcp:8097" if change == "other-target" else None)
    assert plan.phone.cleanups == int(change != "other-target")
    out, err = capsys.readouterr()
    assert "Connected for adult rehearsal" in out and "End capture" in err
    assert PRIVATE not in out + err and str(tmp_path) not in out + err


def test_stop_while_installation_is_rechecked_blocks_pairing(offline, capsys):
    plan = offline

    def observe():
        if plan.phone.hashes == 2:
            write_stop(plan.packet / "observations.json", plan.candidate)

    plan.phone.on_hash = observe
    assert rehearsal.main(["start", *plan.args]) == 1
    assert plan.phone.hashes == 2 and not plan.phone.pairs
    assert rehearsal_workspace.stopped(plan.directory, plan.candidate)
    assert "stop was recorded" in capsys.readouterr().err


def test_stop_reports_unsaved_marker_when_directory_is_not_verifiable(offline, tmp_path, capsys):
    plan = offline
    rehearsal_workspace.create(plan.directory, plan.candidate)
    (plan.directory / rehearsal_workspace.MANIFEST).write_text(PRIVATE)
    draft = tmp_path / "stop.json"
    write_stop(draft, plan.candidate)
    assert rehearsal.main(["resume", *plan.args, "--observations", str(draft)]) == 1
    out, err = capsys.readouterr()
    assert "could not be saved" in err and "End capture" in err
    assert not out and PRIVATE not in err and str(tmp_path) not in err
    assert (plan.directory / rehearsal_workspace.MANIFEST).read_text() == PRIVATE


def test_parser_omits_sensitive_arguments(capsys):
    with pytest.raises(SystemExit) as caught:
        rehearsal.main([PRIVATE])
    assert caught.value.code == 2 and PRIVATE not in capsys.readouterr().err


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_exit_signals_request_teardown_and_restore_the_callers_handler(sig):
    before = signal.getsignal(sig)
    with rehearsal.stop_signals() as stopped:
        signal.raise_signal(sig)
        assert stopped.is_set()
    assert signal.getsignal(sig) == before
