"""Run the complete emulator gate and retain only a small, build-specific result."""

import argparse
import re
from collections import Counter
from pathlib import Path

from . import android_checks as native
from . import packaged_app_smoke, packaged_history, verify_practice
from .android_package import (
    MOBILE,
    PACKAGE,
    PHONE_PACKAGE,
    declared_version,
    installed_bytes,
    stable_apk,
)
from .practice_assets import practice_asset_counts
from .rehearsal_server import require_local_adb
from .verification_report import run_gate, same_json

HANDOFF = {"learners": 2, "recordCloses": 2, "firstRecordRestored": True, "sharedLessonIdIsolated": True,
           "exportSurvivedReportDeletion": True, "exportRemoved": True}


def expected_suites(phone_only):
    expected = Counter({"PhoneSpeechTest": 1, "LessonScoreContractTest": 1, "DisplayedReportTest": 1,
                        "HistoryObservationTest": 1, "HistoryFramesTest": 1, "LearningRecordTest": 2,
                        "PhoneStandTest": 1, "PhoneInterruptTest": 1})
    expected.update({"PhoneOnlyScopeTest": 1} if phone_only else {"CueDeliveryTest": 1, "WearableLessonTest": 2})
    return expected


def expected_totals(phone_only):
    return {name: repeats * native.TEST_COUNTS[name] for name, repeats in expected_suites(phone_only).items()}


def native_totals(completed, phone_only):
    # A class omitted by the runner must fail even if every class that ran passed.
    if Counter(completed) != expected_suites(phone_only):
        raise RuntimeError("Unexpected native suite selection.")
    return expected_totals(phone_only)


def verify(summary, phone_only, skip_build):
    def practice_step(step):
        # Accept only fixed labels even if a future check supplies raw diagnostics.
        summary["stage"] = verify_practice.PracticeStep(step).value

    mobile = MOBILE
    summary["stage"] = "emulator"
    require_local_adb()
    device = native.Emulator()
    api = device.run("shell", "getprop", "ro.build.version.sdk")
    abi = device.run("shell", "getprop", "ro.product.cpu.abi")
    if not re.fullmatch(r"[1-9][0-9]{1,2}", api) or int(api) < 29 or abi not in ("arm64-v8a", "x86_64", "armeabi-v7a", "x86"):
        raise RuntimeError("Unsupported emulator configuration.")
    package = PHONE_PACKAGE if phone_only else PACKAGE
    summary.update(package=package, androidApi=int(api), abi=abi, builtHere=not skip_build)
    summary["stage"] = "build"
    version = declared_version(mobile)
    if not re.fullmatch(r"\d+\.\d+\.\d+", version.name):
        raise ValueError("Expected the three-part companion version.")
    summary.update(version=version.name, versionCode=version.code)
    if not skip_build:
        native.build_android(mobile, device, phone_only)
    summary["stage"] = "artifacts"
    apk = mobile / native.RELEASE_APK
    with stable_apk(apk) as digest, stable_apk(mobile / native.TEST_APK) as test_digest:
        summary.update(apkSha256=digest, instrumentationSha256=test_digest)
        summary["stage"] = "lint-and-install"
        counts = native.check_build(mobile, device, True, phone_only=phone_only, expected_version=version)
        if not same_json(counts, practice_asset_counts()):
            raise ValueError("Missing or inconsistent packaged curriculum check.")
        summary["practiceAssets"] = counts
        installed_bytes(device, native.TEST_PACKAGE, test_digest)
        summary.update(lintWarnings=0, lintErrors=0)
        summary["stage"] = "native"
        native.run_native(device, phone_only=phone_only)
        summary["executions"] = native_totals(device.completed_suites, phone_only)
        for stage, module in (("lesson", packaged_app_smoke), ("history", packaged_history), ("practice", verify_practice)):
            summary["stage"] = stage
            with packaged_app_smoke.fresh_install(device, apk, package):
                installed_bytes(device, package, digest)
                try:
                    if stage == "practice":
                        observation = module.rehearse(device, package, on_step=practice_step)
                        summary["stage"] = stage
                    else:
                        observation = module.rehearse(device, package)
                except packaged_app_smoke.NoticeFailure as error:
                    summary["stage"] = error.stage
                    raise
                if stage == "lesson":
                    if observation not in ("denied-and-retried", "unavailable-typed"):
                        raise RuntimeError("Missing packaged speech observation.")
                    summary["speech"] = observation
                    summary["privacyNotice"] = "opened-and-closed"
                elif stage == "history":
                    if not same_json(observation, HANDOFF):
                        raise RuntimeError("Missing verification of the two-learner handoff or exported file.")
                    summary["handoff"] = observation
                else:
                    if not same_json(observation, verify_practice.EXPECTED):
                        raise RuntimeError("Missing verification of the packaged practice lesson and correction.")
                    summary["practiceResult"] = observation
                installed_bytes(device, package, digest)
            summary[stage] = "passed"
        summary["stage"] = "final-check"
        if declared_version(mobile) != version:
            raise ValueError("Build inputs changed during verification.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="new JSON file for the sanitized result")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--phone-only", action="store_true")
    args = parser.parse_args(argv)
    return run_gate(args.report, "emulator", lambda result: verify(result, args.phone_only, args.skip_build))


if __name__ == "__main__":
    raise SystemExit(main())
