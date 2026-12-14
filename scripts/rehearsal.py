"""Connect or stop one built-in adult rehearsal with fictional records."""

import re
import signal
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import httpx

from . import (
    pilot,
    pilot_evidence,
    pilot_observations,
    rehearsal_workspace,
)
from .android_device_check import DeviceError, Phone
from .android_package import InstalledApkError, installed_bytes
from .inspect_installed import installed_codes
from .local_server import ROOT
from .rehearsal_server import (
    RehearsalError,
    forwarded_to,
    pair,
    require_free_port,
    require_local_adb,
    serve,
)
from .verification_report import read_job, same_json

STOP_RESPONSE = "End capture, disable hands-free mode and follow the agreed response plan."


def packet_identity(args):
    """A stop needs only the original candidate and the matching private directory."""
    private = args.directory.resolve()
    locations = (ROOT, args.packet, getattr(args, "jobs", None))
    if any(private.is_relative_to(location.resolve()) for location in locations if location is not None):
        raise RehearsalError("Keep the private records outside the checkout, worksheet and verification folders.")
    pilot_evidence.require(not args.packet.is_symlink())
    candidate = read_job(args.packet / "candidate.json", {"format": 1})
    if candidate["model"] != "local-practice":
        raise RehearsalError("Use a built-in practice packet. This command cannot start a live tutor.")
    return candidate


def check_observations(args, candidate, *, existing):
    """A stop blocks the connection. Only a matching stop can close these private records."""
    forms, reasons, failed = pilot.read_observation_files(args.packet, args.observations)
    if reasons:
        identity = pilot.blank(candidate)
        if existing and any(form and form.get("rehearsalId") == identity["rehearsalId"]
                            and form.get("candidateSha256") == identity["candidateSha256"]
                            and pilot_observations.stop_reasons(form.get("visits")) for form in forms):
            try:
                rehearsal_workspace.record_stop(args.directory, candidate)
            except rehearsal_workspace.WorkspaceError:
                raise RehearsalError("A stop was recorded in the worksheet but could not be saved in the private "
                                     "directory. Keep the files intact. " + STOP_RESPONSE) from None
        raise RehearsalError("A stop was recorded. " + STOP_RESPONSE)
    if existing and rehearsal_workspace.stopped(args.directory, candidate):
        raise RehearsalError("A stop was recorded for these private records. " + STOP_RESPONSE)
    if failed:
        raise RehearsalError("Could not read every observation file. End capture and check the original files.")
    if not pilot.consistent_setup(forms):
        raise RehearsalError("The observation files describe different audio routes or connections.")
    for form in forms:
        issues = pilot.setup_issues(candidate, form, include_unfinished=False)
        observations = pilot_observations.assess(form["visits"], datetime.now(UTC).date())
        issues.extend(pilot.visit_setup_issues(candidate, form, observations))
        if issues:
            raise RehearsalError(issues[0])
        if False in form["preparation"].values():
            raise RehearsalError("Resolve the preparation marked No before starting this rehearsal.")
        if form["connection"] not in (None, "usb"):
            raise RehearsalError("The selected worksheet uses a different connection. Prepare a USB rehearsal.")


def verify_setup(args, candidate):
    if not same_json(pilot_evidence.verify_packet(args.packet, args.jobs, args.apk), candidate):
        raise RehearsalError("The rehearsal packet changed during setup.")
    pilot.verify_worksheet_html(args.packet, candidate)


def check_device(device, candidate):
    if installed_codes(device)[candidate["package"]] != candidate["versionCode"]:
        raise RehearsalError("Install the matching rehearsal build on a separate test device before connecting.")
    if re.fullmatch(r"emulator-[0-9]+", device.serial):
        if not any(device.run("shell", "getprop", key) == "1" for key in ("ro.kernel.qemu", "ro.boot.qemu")):
            raise RehearsalError("Could not confirm the selected emulator.")
    elif not re.fullmatch(r"usb:[0-9]+(?:[-:/.][0-9]+)*X?", device.run("get-devpath")):
        raise RehearsalError("Use an authorized USB test device or a local Android emulator.")
    installed_bytes(device, candidate["package"], candidate["apkSha256"])


@contextmanager
def stop_signals():
    """Leave teardown to the context managers, including during setup and repeat interrupts."""
    stopped = Event()
    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        for sig in previous:
            signal.signal(sig, lambda *_: stopped.set())
        yield stopped
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def monitor(args, candidate, stopped, device, target, session):
    next_health = 0
    while True:
        finished = stopped.wait(1)
        # Also check on Ctrl+C, so a last saved stop survives disconnection.
        check_observations(args, candidate, existing=True)
        if finished:
            return
        if time.monotonic() >= next_health:
            if forwarded_to(device) != target:
                raise RehearsalError("The lesson connection changed. End the lesson and check the device.")
            session.telemetry()
            next_health = time.monotonic() + 5


def connect(args, stopped):
    candidate = packet_identity(args)
    # Register a saved stop even when a phone, job or build is no longer available.
    check_observations(args, candidate, existing=args.command == "resume")
    require_local_adb()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", args.serial):
        raise RehearsalError("Specify one local emulator or USB serial from adb devices.")
    verify_setup(args, candidate)
    device = Phone(args.serial, candidate["package"])
    check_device(device, candidate)
    require_free_port(device)
    if stopped.is_set():
        return
    open_workspace = rehearsal_workspace.create if args.command == "start" else rehearsal_workspace.reopen
    workspace = open_workspace(args.directory, candidate)
    with serve(workspace) as session:
        check_device(device, candidate)
        verify_setup(args, candidate)
        check_observations(args, candidate, existing=True)
        if stopped.is_set():
            return
        with pair(device, session.host) as target:
            check_observations(args, candidate, existing=True)
            print("Connected for adult rehearsal. Built-in practice only. No live tutor.\n"
                  "Camera frames and questions reach this computer. Use a fictional worksheet.\n"
                  "Open Learner record with line 1 of learner-keys.txt. Use line 2 for the second record.\n"
                  "End the lesson, check sync, close the record and press Ctrl+C to disconnect.\n"
                  "For a safety stop, end capture and use the stop command. Save the worksheet separately.", flush=True)
            monitor(args, candidate, stopped, device, target, session)
    print("Disconnected. Keep the private directory intact for the return visit.")


def main(argv=None):
    parser = pilot.Parser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="command", required=True)
    start = actions.add_parser("start", help="create new private records", allow_abbrev=False)
    resume = actions.add_parser("resume", help="verify and reopen the same records", allow_abbrev=False)
    stop = actions.add_parser("stop", help="permanently stop this rehearsal, even while disconnected", allow_abbrev=False)
    for command in (start, resume, stop):
        command.add_argument("packet", type=Path, help="original built-in practice worksheet folder")
        command.add_argument("directory", type=Path, help="private record directory outside the checkout and worksheet")
    for command in (start, resume):
        command.add_argument("--jobs", required=True, type=Path, help="the six original verification job folders")
        command.add_argument("--apk", required=True, type=Path, help="the verified, already installed standalone build")
        command.add_argument("--serial", required=True, help="one authorized USB test device or local emulator")
        command.add_argument("--observations", action="append", default=[], type=Path,
                             help="saved observer draft, repeat for earlier drafts")
    args = parser.parse_args(argv)
    if args.command == "stop":
        try:
            rehearsal_workspace.record_stop(args.directory, packet_identity(args))
        except (*pilot_evidence.BAD_EVIDENCE, KeyboardInterrupt):
            print("Could not confirm a saved stop. " + STOP_RESPONSE + " Disconnect with Ctrl+C. "
                  "Keep the original packet and private records intact. Do not resume.", file=sys.stderr)
            return 1
        print("Stop saved. These records cannot resume. Check that any active session disconnects. "
              + STOP_RESPONSE + " Save the observer draft separately.")
        return 0
    try:
        with stop_signals() as stopped:
            connect(args, stopped)
    except (RehearsalError, rehearsal_workspace.WorkspaceError, DeviceError, InstalledApkError) as error:
        print(str(error), file=sys.stderr)
        return 1
    except (*pilot_evidence.BAD_EVIDENCE, httpx.HTTPError, KeyboardInterrupt):
        print("Could not complete the rehearsal. End capture and check the original packet, clean checkout, "
              "run ID, APK and device connection.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
