"""Build Android and run the native regressions on an explicitly selected disposable emulator."""

import argparse
import hashlib
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

if __package__:
    from .android_package import (
        PACKAGE,
        PHONE_PACKAGE,
        packaged_version,
        verify_build_contents,
    )
    from .history_batch import UI_FAILURES, HistoryFailure
    from .local_server import ROOT, local_server
else:
    from android_package import (
        PACKAGE,
        PHONE_PACKAGE,
        packaged_version,
        verify_build_contents,
    )
    from history_batch import UI_FAILURES, HistoryFailure
    from local_server import ROOT, local_server

NATIVE = Path("modules/edulens-glasses/android/build")
RELEASE_APK = Path("android/app/build/outputs/apk/release/app-release.apk")
TEST_APK = NATIVE / "outputs/apk/androidTest/debug/edulens-glasses-debug-androidTest.apk"
TEST_PACKAGE = "ai.edulens.glasses.test"
RUNNER = f"{TEST_PACKAGE}/androidx.test.runner.AndroidJUnitRunner"
TEST_COUNTS = {"WearableLessonTest": 7, "CueDeliveryTest": 8, "LearningRecordTest": 12, "PhoneStandTest": 1, "PhoneInterruptTest": 1,
               "DisplayedReportTest": 1, "LessonScoreContractTest": 1, "PhoneSpeechTest": 10,
               "PackagedHistoryPerformanceTest": 1, "HistoryObservationTest": 9, "HistoryFramesTest": 4,
               "PhoneOnlyScopeTest": 3}


def check_results(output, class_name):
    """Android reports test failures, skips and assumption failures in its instrumentation protocol."""
    expected = TEST_COUNTS[class_name]
    results = re.split(r"^INSTRUMENTATION_STATUS_CODE: (-?\d+)\s*$", output, flags=re.MULTILINE)
    started, finished = set(), set()
    for block, code in zip(results[::2][:-1], results[1::2], strict=True):
        if code == "2" and class_name == "PackagedHistoryPerformanceTest" and started == {"restoreAndScroll"} and not finished:
            marker = re.fullmatch(r"\s*INSTRUMENTATION_STATUS: historyFailure=([a-z-]+)\s*", block)
            if marker and marker[1] in UI_FAILURES:
                raise HistoryFailure(marker[1])
            raise RuntimeError("Unrecognized history failure marker.")
        names = re.findall(r"^INSTRUMENTATION_STATUS: class=(\S+)", block, re.MULTILINE)
        cases = re.findall(r"^INSTRUMENTATION_STATUS: test=(\S+)", block, re.MULTILINE)
        if names != [f"ai.edulens.glasses.{class_name}"] or len(cases) != 1:
            raise RuntimeError(f"{class_name} received a missing or unexpected test identifier.")
        case = cases[0]
        if class_name == "PackagedHistoryPerformanceTest" and case != "restoreAndScroll":
            raise RuntimeError("Missing the expected packaged history exercise.")
        if code == "1" and case not in started:
            started.add(case)
        elif code == "0" and case in started and case not in finished:
            finished.add(case)
        else:
            label = case if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,100}", case) else "unknown"
            raise RuntimeError(f"{class_name}.{label} failed, skipped or repeated (status {code}).")
    completed = len(finished)
    if (started != finished or completed != expected
            or re.findall(r"^INSTRUMENTATION_CODE: (-?\d+)\s*$", output, re.MULTILINE) != ["-1"]):
        raise RuntimeError(f"{class_name} expected {expected} successful executions, received {completed}.")
    print(f"{class_name} passed ({completed} tests)", flush=True)


class Emulator:
    def __init__(self):
        self.completed_suites = []
        self.serial = os.environ.get("ANDROID_SERIAL", "")
        if not re.fullmatch(r"emulator-\d+", self.serial):
            raise RuntimeError("Set ANDROID_SERIAL to an emulator, such as emulator-5554.")
        sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
        self.adb = shutil.which("adb") or (str(Path(sdk) / "platform-tools/adb") if sdk else None)
        if not self.adb:
            raise RuntimeError("Set ANDROID_HOME to your Android SDK or put adb on PATH.")
        is_emulator = any(self.run("shell", "getprop", prop) == "1" for prop in ("ro.kernel.qemu", "ro.boot.qemu"))
        if not is_emulator or self.run("shell", "getprop", "sys.boot_completed") != "1":
            raise RuntimeError(f"Start the selected Android emulator and wait for it to finish booting: {self.serial}")

    def run(self, *args, timeout=60):
        result = subprocess.run([self.adb, "-s", self.serial, *args], capture_output=True, text=True, timeout=timeout, check=False)
        if result.returncode:
            raise RuntimeError(f"adb failed on {self.serial}: {result.stderr.strip()} {result.stdout.strip()}")
        return result.stdout.strip()

    def clear_test_data(self):
        if self.run("shell", "pm", "clear", TEST_PACKAGE) != "Success":
            raise RuntimeError("Could not reset the EduLens instrumented test package.")

    @contextmanager
    def reverse(self, port, address):
        device = f"tcp:{port}"
        previous = None
        for line in self.run("reverse", "--list").splitlines():
            columns = line.split()
            if len(columns) >= 2 and columns[-2] == device:
                previous = columns[-1]
        self.run("reverse", device, "tcp:" + address.rsplit(":", 1)[1])
        try:
            yield
        finally:
            if previous is None:
                self.run("reverse", "--remove", device)
            else:
                self.run("reverse", device, previous)

    def test(self, cls, **options):
        self.clear_test_data()
        args = ["shell", "am", "instrument", "-w", "-r", "-e", "class", f"ai.edulens.glasses.{cls}"]
        for key, value in options.items():
            args.extend(["-e", key, value])
        check_results(self.run(*args, RUNNER, timeout=240), cls)
        self.completed_suites.append(cls)


def check_lint(reports):
    """Both native lint reports must be complete and clean."""
    text = (reports / "lint-results-debug.txt").read_text().strip()
    document = ET.parse(reports / "lint-results-debug.xml").getroot()
    if text not in ("No issues found.", "0 errors, 0 warnings") or document.tag != "issues":
        raise RuntimeError("Expected a clean Android lint summary. Review the native lint reports.")
    for issue in document.findall("issue"):
        if issue.get("severity") != "Information":
            raise RuntimeError("Android lint XML contains an error, warning or unknown severity.")
    print("Android lint passed (0 errors, 0 warnings)", flush=True)


def build_android(mobile, emulator, phone_only):
    abi = emulator.run("shell", "getprop", "ro.product.cpu.abi")
    subprocess.run(
        ["./gradlew", ":edulens-glasses:assembleDebugAndroidTest", ":edulens-glasses:lintDebug",
         ":app:assembleRelease", f"-PreactNativeArchitectures={abi}"],
        cwd=mobile / "android", env=os.environ | {"CI": "1", "NODE_ENV": "production",
                                                 "EDULENS_PHONE_ONLY": "1" if phone_only else "0"}, check=True,
    )


def check_build(mobile, emulator, skip_build, *, phone_only=False, expected_version=None):
    if not skip_build:
        build_android(mobile, emulator, phone_only)
    check_lint(mobile / NATIVE / "reports")
    release = mobile / RELEASE_APK
    if not release.is_file() or not release.stat().st_size:
        raise RuntimeError(f"Release APK missing or empty: {release}")
    test_apk = mobile / TEST_APK
    if not test_apk.is_file() or not test_apk.stat().st_size:
        raise RuntimeError(f"Test APK missing or empty: {test_apk}")
    version = packaged_version(release, package=PHONE_PACKAGE if phone_only else PACKAGE)
    if expected_version is not None and version != expected_version:
        raise ValueError("The build and checkout versions differ.")
    counts = verify_build_contents(release)
    if verify_build_contents(test_apk, instrumentation=True) != counts:
        raise RuntimeError("The observer and companion report catalogs differ.")
    if emulator.run("install", "-t", "-r", str(test_apk), timeout=180).splitlines()[-1:] != ["Success"]:
        raise RuntimeError("Failed to install the instrumented test APK.")
    return counts


def run_suites(emulator, work, *, phone_only=False):
    keys = {purpose: secrets.token_urlsafe(32) for purpose in ("learner", "sibling", "save", "restore", "phone", "interrupted")}
    digests = ",".join(hashlib.sha256(key.encode()).hexdigest() for key in keys.values())
    environment = {
        "OPENAI_API_KEY": "", "EDULENS_REALTIME_MODEL": "", "PYTHON_DOTENV_DISABLED": "1",
        "EDULENS_RECORD_DB": str(work / "learning.sqlite3"), "EDULENS_RECORD_KEY_HASHES": digests,
    }
    emulator.test("PhoneSpeechTest")
    emulator.test("LessonScoreContractTest")
    emulator.test("DisplayedReportTest")
    emulator.test("HistoryObservationTest")
    emulator.test("HistoryFramesTest")
    if phone_only:
        emulator.test("PhoneOnlyScopeTest")
    else:
        emulator.test("CueDeliveryTest")
        emulator.test("WearableLessonTest")
        with (
            local_server(application="tests.api.glasses_emulator:app", ready_path="/openapi.json", **environment) as host,
            emulator.reverse(18949, host),
        ):
            emulator.test("WearableLessonTest", lessonEndpoint="ws://127.0.0.1:18949/api/v1/glasses/live")
    with local_server(**environment) as host, emulator.reverse(8000, host):
        stamp = str(int(time.time() * 1000))
        for mode in ["save", "restore"]:
            emulator.test("LearningRecordTest", recordKey=keys["learner"], siblingKey=keys["sibling"],
                          recordStamp=stamp, recordMode=mode, collisionKey=keys[mode])
        emulator.test("PhoneStandTest", phoneStandKey=keys["phone"])
    with local_server(application="tests.api.interrupted_lesson:app", **environment) as host, emulator.reverse(8000, host):
        emulator.test("PhoneInterruptTest", phoneStandKey=keys["interrupted"])


def run_native(emulator, *, phone_only):
    with tempfile.TemporaryDirectory(prefix="edulens-android-") as directory:
        try:
            emulator.run("shell", "input", "keyevent", "KEYCODE_WAKEUP")
            emulator.run("shell", "wm", "dismiss-keyguard")
            run_suites(emulator, Path(directory), phone_only=phone_only)
        finally:
            emulator.clear_test_data()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-build", action="store_true", help="use an existing build and check its lint report")
    parser.add_argument("--mobile-dir", type=Path, default=ROOT / "mobile", help="mobile project containing the Gradle build")
    parser.add_argument("--phone-only", action="store_true", help="require the local phone rehearsal build")
    options = parser.parse_args()
    emulator = Emulator()
    check_build(options.mobile_dir.resolve(), emulator, options.skip_build, phone_only=options.phone_only)
    run_native(emulator, phone_only=options.phone_only)
    print("All Android checks passed.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, ET.ParseError) as error:
        sys.exit(str(error))
