"""Rehearse a signed, in-place EduLens upgrade with offline lesson edits and a lost sync reply."""

import argparse
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

import httpx

if __package__:
    from .android_history import _recorder
    from .android_package import (
        installed_bytes,
        packaged_version,
        stable_apk,
        verify_manifest,
    )
    from .local_server import local_server
    from .measure_history import ENDPOINT, record_service, report, require, sync
    from .packaged_app_smoke import (
        CAMERA,
        PACKAGE,
        Emulator,
        Screen,
        fresh_install,
        verify_microphone_denied,
    )
    from .packaged_history import check_server
    from .upgrade_recovery import RecoveryFixture
    from .verify_android_signer import verify, verify_glasses
else:
    from android_history import _recorder
    from android_package import (
        installed_bytes,
        packaged_version,
        stable_apk,
        verify_manifest,
    )
    from local_server import local_server
    from measure_history import ENDPOINT, record_service, report, require, sync
    from packaged_app_smoke import (
        CAMERA,
        PACKAGE,
        Emulator,
        Screen,
        fresh_install,
        verify_microphone_denied,
    )
    from packaged_history import check_server
    from upgrade_recovery import RecoveryFixture
    from verify_android_signer import verify, verify_glasses

from scripts.verification_report import run_gate, same_json
from src.api.record_store import removal_receipt


@dataclass(frozen=True)
class Build:
    path: Path
    version: int
    sha256: str
    version_name: str = ""
    signer: str = ""


def inspect_apk(apk, expected_signer):
    if not apk.is_file():
        raise ValueError("Supply a readable signed APK for every requested build.")
    with stable_apk(apk) as digest:
        signer = verify(apk, expected_signer)
        version = packaged_version(apk)
    return Build(apk, version.code, digest, version.name, signer)


def private_copy(build, directory, role, *, glasses):
    """Only install the bytes verified before the rehearsal, even if an input is rebuilt during it."""
    path = directory / f"{role}.apk"
    with build.path.open("rb") as source, path.open("xb") as target:
        shutil.copyfileobj(source, target)
    with stable_apk(path) as digest:
        require(digest == build.sha256, "A build changed after its signature was checked.")
        verify_manifest(path, verify_glasses(path) if glasses else {})
    return replace(build, path=path)


def verify_installed(device, build):
    # Compare the installed base APK itself with the already signature-verified input.
    installed_bytes(device, PACKAGE, build.sha256)
    details = device.run("shell", "dumpsys", "package", PACKAGE)
    versions = re.findall(r"^\s*versionCode=(\d+)\b", details, re.MULTILINE)
    require(versions == [str(build.version)], "The emulator reported an unexpected installed version code.")


def seed_history(client):
    # Seed two genuine format-1 entries with distinct timestamps. Each APK restores
    # them using its own sync protocol and on-device journal implementation.
    first, older = report(0), report(1)
    first["seconds"] = 13
    older.update(started=first["started"] - 60_000, seconds=9)
    old_rows = [{k: v for k, v in entry.items() if k not in {"lessonId", "displayed", "heard"}}
                for entry in (first, older)]
    client.post(ENDPOINT, params={"format": 1}, json={"entries": old_rows}).raise_for_status()
    rows = [row | {"lessonId": f"legacy-{row['started']}"} for row in old_rows]
    # A separate, uniquely identified modern report is the deletion target.
    victim = rows[1] | {"lessonId": str(uuid4()), "seconds": 17, "started": older["started"] - 60_000}
    sync(client, entries=[victim])
    rows.append(victim)
    check_server(client, rows)
    return rows


def record_settings(screen):
    screen.tap(screen.wait("Learner record", exact=True, scroll=True))


def enter_key(screen, key, *, interrupted=False):
    screen.fill_learner_key(key)
    screen.tap(screen.wait("Open and restore record", exact=True, scroll=True))
    if interrupted:
        screen.wait("Cannot reach the record server", scroll="up")
        return
    # This actionable control is available only once the native open-and-sync completed.
    screen.wait("Sync learner record", exact=True, scroll=True)


def restart(screen):
    screen.emulator.run("shell", "am", "force-stop", PACKAGE)
    screen.launch()


def lesson_app():
    """Start only the product lesson route, without a record endpoint or a tutor provider."""
    from fastapi import FastAPI

    from src.api import glasses

    app = FastAPI()
    app.include_router(glasses.router)
    app.dependency_overrides[glasses.lesson_tutor] = lambda: None
    return app


PROFILE = {"revision": 1, "stage": "High school", "language": "English", "goal": "Review later", "support": "Slower speech"}


def expected_save(data, lesson_id):
    require(data.get("lessonId") == lesson_id and data.get("kind") == "EduLens home practice"
            and data.get("pending") is True and data.get("flagged") is False,
            "The previous build did not export the pending phone lesson.")
    known = {"source": "phone_stand", "questions": 1, "answers": 1, "displayed": 1, "guided": False,
             "attempts": [], "cues": 0}
    require(same_json({k: data.get(k) for k in known}, known)
            and data.get("check") is None and data.get("practice") is None,
            "The offline typed lesson did not retain the expected turn and display counts.")
    require(type(data.get("started")) is int and data["started"] > 0
            and type(data.get("seconds")) is int and data["seconds"] >= 0
            and type(data.get("heard")) is int and data["heard"] in (0, 1),
            "The offline report has invalid timing or playback counts.")
    return known | {key: data[key] for key in ("lessonId", "started", "seconds", "heard")}


def export_pending(screen):
    # Use the filename proposed by the previous app to establish the new UUID before the upgrade.
    picker = ("com.google.android.documentsui", "com.android.documentsui")
    screen.tap(screen.wait("Export this report", exact=True, scroll=True))
    field = screen.wait("edulens-home-practice-", widget="android.widget.EditText", packages=picker)
    match = re.fullmatch(r"edulens-home-practice-([a-f0-9-]{36})(?:\.json)?", field.get("text", ""))
    require(match is not None and str(UUID(match[1])) == match[1], "The offline report must have a generated lesson ID.")
    lesson_id = match[1]
    path = f"/sdcard/Download/edulens-home-practice-{lesson_id}.json"
    device = screen.emulator
    device.run("shell", "test", "!", "-e", path)
    try:
        screen.tap(screen.wait("Save", exact=True, packages=picker))
        screen.wait("Export this report", exact=True)
        return expected_save(json.loads(device.run("exec-out", "cat", path)), lesson_id)
    finally:
        device.run("shell", "rm", "-f", path)


def open_earlier_lesson(screen, number, details):
    # A history row only includes device and duration for tied timestamps.
    # Check those fields on the report itself before using any of its actions.
    screen.tap(screen.wait("Browse lesson history", exact=True, scroll=True))
    screen.tap(screen.wait(f"Lesson {number} ·"))
    screen.wait("Earlier lesson", exact=True, scroll="up")
    screen.wait(details, scroll=True)


def queue_changes(screen, lesson_host):
    device = screen.emulator
    # A preference edit requires the previous process's in-memory key. The record
    # transport is offline, so its failed save must leave the queued change on disk.
    screen.tap(screen.wait("Review later", exact=True, scroll=True))
    screen.tap(screen.wait("Slower speech", exact=True, scroll=True))
    screen.tap(screen.wait("Save preferences", exact=True, scroll=True))
    screen.wait("1 pending.", scroll="up")
    restart(screen)
    screen.tap(screen.wait("Mark result for review", exact=True, scroll=True))
    screen.wait("Family correction", scroll="up")
    open_earlier_lesson(screen, 1, "Glasses · 17s")
    screen.tap(screen.wait("Delete report", scroll=True))
    screen.wait("Glasses · 17s")
    screen.tap(screen.wait("Delete", exact=True))
    screen.wait("This lesson is no longer available", scroll="up")

    # Only lesson traffic is possible through this route. The selected journal survives
    # restart while the saved learner key is absent from memory.
    device.run("shell", "pm", "grant", PACKAGE, CAMERA)
    verify_microphone_denied(device)
    with device.reverse(8000, lesson_host):
        screen.tap(screen.wait("Start phone-stand lesson", exact=True, scroll="up"))
        screen.wait("Camera on.")
        screen.tap(screen.wait("", widget="android.widget.EditText"))
        device.run("shell", "input", "text", "equation%sexample")
        screen.hide_keyboard()
        screen.tap(screen.wait("Send", exact=True, scroll=True))
        screen.wait("The example is", scroll="up")
        screen.tap(screen.wait("End lesson", exact=True, scroll=True))
        # Dismissal of the native activity can precede the JS refresh. Resolve to the
        # latest report after an independent process launch instead of trusting selection.
        screen.wait("Start phone-stand lesson", exact=True, scroll="up")
    restart(screen)
    screen.wait("Waiting to save to learner record", scroll=True)
    saved = export_pending(screen)
    verify_microphone_denied(device)
    record_settings(screen)
    screen.wait("4 pending.", scroll=True)
    return saved


def verify_before_upload(client, rows):
    check_server(client, rows)
    state, _ = sync(client)
    require(state["profile"] is None and not state["reviewDeleted"] and not state["unconfirmedRemovals"],
            "An offline change reached the server prematurely.")


def verify_committed(state, rows, saved):
    flag, sibling, victim = rows
    require(state["fullSnapshot"] is True and same_json(state["entries"], [saved, flag, sibling]),
            "The restored reports differ from the offline export or the two original lessons.")
    require(state["flagged"] == [flag["lessonId"]] and state["removed"] == [victim["lessonId"]]
            and not state["reviewDeleted"] and not state["unconfirmedRemovals"],
            "The offline flag or deletion was lost or applied to the wrong lesson.")
    profile = state["profile"] or {}
    require(same_json({k: v for k, v in profile.items() if k != "versionToken"}, PROFILE)
            and re.fullmatch(r"[a-f0-9]{32}", profile.get("versionToken", "")) is not None,
            "The interrupted preference edit was lost, changed or applied more than once.")


def verify_cut(exchanges, *, recovery=False):
    require(len(exchanges) == 1, "Expected one interrupted upload before restarting the app.")
    response = exchanges[0]
    require(response["status"] == 200 and response["fault"] == ("recovery-flag" if recovery else "write")
            and type(response["format"]) is int and response["format"] == 4
            and response["profileAccepted"] is (not recovery)
            and type(response["deliveredBytes"]) is int and type(response["responseBytes"]) is int
            and 0 < response["deliveredBytes"] == response["responseBytes"] // 2,
            "The server did not commit the upload before the acknowledgement was cut.")
    expected = {"postedEntries": 1 if recovery else 2, "postedFlags": 1, "postedDeletes": 0 if recovery else 1,
                "postedProfile": not recovery, "full": False}
    require(all(type(response.get(k)) is type(v) and response[k] == v for k, v in expected.items()),
            "The interrupted upload did not contain the expected changes.")
    return {k: response[k] for k in (*expected, "format", "responseBytes", "deliveredBytes", "profileAccepted")}


def flagged_original(screen):
    open_earlier_lesson(screen, 2, "Phone stand · 13s")
    screen.wait("Family correction", scroll="up")


def install_update(device, build):
    result = device.run("install", "-r", str(build.path), timeout=180)
    require(result.splitlines()[-1:] == ["Success"], "The in-place APK update failed.")
    verify_installed(device, build)


def exercise(device, client, lesson_host, key, previous, candidate, *, rows=None, audit=None):
    if rows is None:
        rows = seed_history(client)
    if audit is None:
        audit = {}
    online = str(client.base_url).rstrip("/")
    screen = Screen(device)
    try:
        verify_installed(device, previous)
        audit["stage"] = "open-previous"
        with device.reverse(8000, online):
            screen.launch()
            record_settings(screen)
            enter_key(screen, key)
        audit["stage"] = "offline-edits"
        saved = queue_changes(screen, lesson_host)
        verify_before_upload(client, rows)

        audit["stage"] = "install-candidate"
        install_update(device, candidate)
        screen.launch()
        flagged_original(screen)
        record_settings(screen)
        screen.wait("4 pending.", scroll=True)
        verify_before_upload(client, rows)
        audit.update(stage="cut-candidate-reply", pendingAfterUpgrade=4)

        # Hold no acknowledgement on the phone: let SQLite commit all four changes and
        # send only half the reply body, with the original HTTP Content-Length.
        with _recorder(client.base_url.netloc.decode()) as (proxy, exchanges), device.reverse(8000, proxy):
            enter_key(screen, key, interrupted=True)
            audit["candidateCut"] = verify_cut(exchanges)
        committed, _ = sync(client)
        verify_committed(committed, rows, saved)
        reconnect_twice(screen, client, key, committed, "candidate", 4, audit,
                        lambda state: verify_committed(state, rows, saved))
        return committed
    finally:
        screen.close()


def reconnect_twice(screen, client, key, expected, role, pending, audit, verify_state):
    field = role + "Reconnects"
    audit[field] = 0
    for attempt in (1, 2):
        audit["stage"] = f"{role}-reconnect-{attempt}"
        restart(screen)
        record_settings(screen)
        if attempt == 1:
            screen.wait(f"{pending} pending.", scroll=True)
        with screen.emulator.reverse(8000, str(client.base_url).rstrip("/")):
            enter_key(screen, key)
            screen.wait("Confirmed lessons can be restored", scroll="up")
            observed, _ = sync(client)
            verify_state(observed)
            require(same_json(observed, expected), "A replay changed a confirmed report, deletion, preference or sync version.")
        screen.wait("High school · English · Review later · Slower speech", scroll=True)
        audit[field] += 1


def queue_recovery_edit(device, client, committed):
    """Flag the previously untouched, older lesson after dropping the in-memory key."""
    screen = Screen(device)
    try:
        restart(screen)
        open_earlier_lesson(screen, 1, "Glasses · 9s")
        screen.tap(screen.wait("Mark result for review", exact=True, scroll=True))
        screen.wait("Family correction", scroll="up")
        record_settings(screen)
        screen.wait("1 pending.", scroll=True)
        device.run("shell", "am", "force-stop", PACKAGE)
        require(same_json(sync(client)[0], committed), "The offline correction unexpectedly reached the candidate server.")
    finally:
        screen.close()


def verify_recovered_change(before, after, key):
    """Only the second flag and the snapshot identities derived from it may change."""
    entries = before["entries"]
    ids = [row["lessonId"] for row in entries[1:]]
    require(len(entries) == 3 and len(set(ids)) == 2 and before["flagged"] == ids[:1]
            and type(before["cursor"]) is int and before["cursor"] == 3,
            "The saved candidate has an unexpected flag baseline.")
    version = before["cursor"] + 1
    token = after["syncToken"]
    require(type(after["cursor"]) is int and token != before["syncToken"] and isinstance(token, str)
            and re.fullmatch("[0-9a-f]{32}", token),
            "Recovery did not advance the expected snapshot and legacy removal receipts.")
    # Recompute each receipt from the known original lesson. A well-formed digest alone
    # would also accept swapped receipts, leaving the phone unable to confirm a later deletion.
    receipts = {row["lessonId"]: removal_receipt(key, row["lessonId"], row, version, token)
                for row in entries[1:]}
    expected = before | {"flagged": ids, "cursor": version, "syncToken": token, "legacyDeleteTokens": receipts}
    require(same_json(after, expected), "Recovery changed more than the single offline correction.")


def exercise_recovery(device, client, key, recovery, committed, audit):
    restored, _ = sync(client)
    require(same_json(restored, committed), "The recovery server disagrees with the last confirmed candidate snapshot.")
    audit["stage"] = "install-recovery"
    install_update(device, recovery)
    screen = Screen(device)
    try:
        screen.launch()
        open_earlier_lesson(screen, 1, "Glasses · 9s")
        screen.wait("Family correction", scroll="up")
        record_settings(screen)
        screen.wait("1 pending.", scroll=True)
        audit.update(pendingAfterRecoveryInstall=1, stage="cut-recovery-reply")
        with (_recorder(client.base_url.netloc.decode(), recovery_flag=True) as (proxy, exchanges),
              device.reverse(8000, proxy)):
            enter_key(screen, key, interrupted=True)
            audit["recoveryCut"] = verify_cut(exchanges, recovery=True)
        confirmed, _ = sync(client)
        verify_recovered_change(committed, confirmed, key)
        reconnect_twice(screen, client, key, confirmed, "recovery", 1, audit,
                        lambda state: verify_recovered_change(committed, state, key))
        audit["stage"] = "recovery-final-check"
        verify_installed(device, recovery)
        verify_microphone_denied(device)
        audit["finalState"] = {"reports": len(confirmed["entries"]), "flagged": len(confirmed["flagged"]),
                               "deleted": len(confirmed["removed"]), "profileRevision": confirmed["profile"]["revision"],
                               "pending": 0, "recoveryCursorAdvance": confirmed["cursor"] - restored["cursor"]}
        return confirmed["syncToken"]
    finally:
        screen.close()


def _builds(previous_apk, candidate_apk, recovery_apk, expected_signer):
    previous = inspect_apk(previous_apk, expected_signer)
    candidate = inspect_apk(candidate_apk, expected_signer)
    if candidate.version <= previous.version:
        raise ValueError("The candidate version code must be higher than the previous version code.")
    builds = {"previous": previous, "candidate": candidate}
    if recovery_apk is not None:
        recovery = inspect_apk(recovery_apk, expected_signer)
        if recovery.version <= candidate.version:
            raise ValueError("Use a compatible recovery APK with a higher version code than the candidate.")
        builds["recovery"] = recovery
    return builds


def rehearse(previous_apk, candidate_apk, expected_signer, *, recovery_apk=None, glasses=False, audit=None):
    if audit is None:
        audit = {}
    audit.update(stage="signed-inputs", package=PACKAGE, syntheticRecords=True, glassesConfigurationVerified=False)
    builds = _builds(previous_apk, candidate_apk, recovery_apk, expected_signer)
    with TemporaryDirectory(prefix="edulens-upgrade-") as temp, socket.socket() as offline:
        directory = Path(temp)
        checked = {role: private_copy(build, directory, role, glasses=glasses and role != "previous")
                   for role, build in builds.items()}
        audit["builds"] = {role: {"versionCode": b.version, "version": b.version_name, "apkSha256": b.sha256,
                                  "signerSha256": b.signer} for role, b in checked.items()}
        audit.update(glassesConfigurationVerified=glasses, stage="emulator")
        device = Emulator()
        api, abi = (device.run("shell", "getprop", prop) for prop in ("ro.build.version.sdk", "ro.product.cpu.abi"))
        require(re.fullmatch("[1-9][0-9]{1,2}", api) and int(api) >= 29
                and abi in ("arm64-v8a", "x86_64", "armeabi-v7a", "x86"),
                "Use a supported Android emulator on API 29 or later.")
        audit.update(androidApi=int(api), abi=abi, stage="initial-history")
        key = secrets.token_hex(24)
        fixture = RecoveryFixture(directory / "records")
        with record_service(fixture.candidate, key, 4) as client:
            rows = seed_history(client)
        audit["stage"] = "verify-backup"
        fixture.checkpoint()
        offline.bind(("127.0.0.1", 0))
        audit["stage"] = "install-previous"
        with (
            local_server(application="scripts.packaged_upgrade:lesson_app", ready_path="/openapi.json",
                         OPENAI_API_KEY="", EDULENS_REALTIME_MODEL="", PYTHON_DOTENV_DISABLED="1",
                         EDULENS_RECORD_DB="", EDULENS_RECORD_KEY_HASHES="") as lesson_host,
            device.reverse(8000, f"127.0.0.1:{offline.getsockname()[1]}"),
            fresh_install(device, checked["previous"].path),
        ):
            with record_service(fixture.candidate, key, 4) as client:
                verify_before_upload(client, rows)
                committed = exercise(device, client, lesson_host, key, checked["previous"], checked["candidate"],
                                     rows=rows, audit=audit)
                if recovery_apk is not None:
                    audit["stage"] = "offline-recovery-edit"
                    queue_recovery_edit(device, client, committed)
            if recovery_apk is not None:
                audit["stage"] = "restore-and-compare"
                audit["databaseRecovery"] = fixture.recover()
                with record_service(fixture.restored, key, 4) as client:
                    token = exercise_recovery(device, client, key, checked["recovery"], committed, audit)
                audit["stage"] = "verify-replayed-database"
                audit["finalDatabase"] = fixture.verify_final(token)
            audit["stage"] = "remove-fixture"
    return tuple(builds.values())


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--previous-apk", required=True, type=Path)
    cli.add_argument("--candidate-apk", required=True, type=Path)
    cli.add_argument("--recovery-apk", type=Path, help="add recovery on a compatible, higher-code APK")
    cli.add_argument("--glasses", action="store_true", help="check packaged candidate and recovery integration settings")
    cli.add_argument("--report", type=Path, help="new file for a sanitized result, including any failed stage")
    cli.add_argument("--expected-sha256", default=os.environ.get("EDULENS_RELEASE_CERT_SHA256", ""),
                     help="trusted SHA-256 fingerprint of the shared signing certificate")
    args = cli.parse_args(argv)

    def run(audit):
        try:
            rehearse(args.previous_apk, args.candidate_apk, args.expected_sha256,
                     recovery_apk=args.recovery_apk, glasses=args.glasses, audit=audit)
        except (KeyError, TypeError, IndexError, OverflowError, ET.ParseError, httpx.HTTPError, subprocess.SubprocessError):
            raise RuntimeError("The emulator or server returned invalid upgrade evidence.") from None

    return run_gate(args.report, "emulator", run)


if __name__ == "__main__":
    sys.exit(main())
