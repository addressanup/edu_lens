"""Measure first visible report, history opening and scrolling on a disposable Android release install."""

import argparse
import re
import secrets
import sys
from contextlib import redirect_stdout
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .android_checks import TEST_APK, TEST_PACKAGE, Emulator
    from .android_history import measurement_environment, metric_range
    from .android_package import (
        MOBILE,
        PACKAGE,
        installed_bytes,
        packaged_version,
        stable_apk,
    )
    from .history_batch import history_batch, history_step, read_metrics, run_command
    from .measure_history import SIZES, record_service, report, require, sync, verify
    from .packaged_app_smoke import Screen, fresh_install
else:
    from android_checks import TEST_APK, TEST_PACKAGE, Emulator
    from android_history import measurement_environment, metric_range
    from android_package import (
        MOBILE,
        PACKAGE,
        installed_bytes,
        packaged_version,
        stable_apk,
    )
    from history_batch import history_batch, history_step, read_metrics, run_command
    from measure_history import SIZES, record_service, report, require, sync, verify
    from packaged_app_smoke import Screen, fresh_install

from scripts.rehearsal_server import require_local_adb

MEASUREMENT_VERSION = 2


def history_entries(size):
    """Give each fictional report a visible identity, including reports with the same start time."""
    entries = [report(i) for i in range(size)]
    ordered = sorted(entries, key=lambda entry: (-entry["started"], entry["lessonId"]))
    for seconds, entry in enumerate(reversed(ordered), 1):
        entry["seconds"] = seconds
    return entries


def check_metrics(data, size):
    counters = {"firstReportMs", "historyMs", "frames", "jankyFrames"}
    require(isinstance(data, dict) and set(data) == counters | {"firstVisibleLessons", "firstVisibleSeconds"},
            "Missing or unexpected UI measurement.")
    positions = data["firstVisibleLessons"]
    require(isinstance(positions, list) and len(positions) == 4 and positions[0] == size
            and all(type(p) is int and 0 < p <= size for p in positions)
            and all(a > b for a, b in pairwise(positions)),
            "The history did not advance through three swipes from its newest lesson.")
    seconds = data["firstVisibleSeconds"]
    require(isinstance(seconds, list) and all(type(value) is int for value in seconds) and seconds == positions,
            "A visible lesson position did not match its seeded duration.")
    require(all(type(data[key]) is int and 0 <= data[key] < 2**63 for key in counters)
            and min(data["firstReportMs"], data["historyMs"], data["frames"]) > 0
            and max(data["firstReportMs"], data["historyMs"]) <= 15_000
            and data["jankyFrames"] <= data["frames"], "Invalid Android UI timing or frame counters.")


def exercise(device, key, size):
    screen = Screen(device)
    try:
        screen.launch()
        screen.tap(screen.wait("Learner record", exact=True, scroll=True))
        screen.fill_learner_key(key)
        screen.wait("Open and restore record", exact=True, scroll=True)
        # Emulator.test clears only its instrumentation package before starting.
        # The release app remains in the foreground with a fresh synthetic key.
        with redirect_stdout(sys.stderr):
            device.test("PackagedHistoryPerformanceTest", packagedHistorySize=str(size))
        with history_step("ui-metrics"):
            result = read_metrics(device.run("shell", "run-as", TEST_PACKAGE, "cat", "files/history-ui.json"))
            check_metrics(result, size)
        return result
    finally:
        screen.close()


def trial(device, apk, size, app_digest, test_digest):
    entries = history_entries(size)
    key = secrets.token_hex(24)
    with (
        TemporaryDirectory(prefix="edulens-ui-") as directory,
        record_service(Path(directory) / "reports.sqlite3", key, 4) as client,
        fresh_install(device, apk),
        device.reverse(8000, str(client.base_url).rstrip("/")),
    ):
        state = None
        for offset in range(0, size, 100):
            state, _ = sync(client, state, entries=entries[offset:offset + 100])
        with history_step("installed-before"):
            installed_bytes(device, PACKAGE, app_digest)
            installed_bytes(device, TEST_PACKAGE, test_digest)
        with history_step("packaged-observation"):
            metrics = exercise(device, key, size)
        with history_step("installed-after"):
            installed_bytes(device, TEST_PACKAGE, test_digest)
            installed_bytes(device, PACKAGE, app_digest)
        # Opening and scrolling are read-only, even with same-time entries.
        with history_step("snapshot-check"):
            final, _ = sync(client)
            verify(final, entries, full=True)
            require(final["cursor"] == state["cursor"], "Browsing unexpectedly changed the learner journal.")
        return metrics


def summarize(trials):
    frames = sum(t["frames"] for t in trials)
    janky = sum(t["jankyFrames"] for t in trials)
    summary = {name: metric_range([trial[name] for trial in trials])
               for name in ("firstReportMs", "historyMs", "frames", "jankyFrames")}
    return {"trials": trials, "summary": summary, "completedTrials": len(trials),
            "verifiedSwipes": sum(len(t["firstVisibleLessons"]) - 1 for t in trials),
            "medianFirstReportMs": summary["firstReportMs"]["median"], "medianHistoryMs": summary["historyMs"]["median"],
            "frames": frames, "jankyFrames": janky, "jankyPercent": round(100 * janky / frames, 2)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", required=True, type=Path)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--size", choices=SIZES, type=int, help="Run a single history size for diagnostics")
    parser.add_argument("--test-apk", type=Path, default=MOBILE / TEST_APK, help="expected installed instrumentation APK")
    parser.add_argument("--report", type=Path, help="new JSON file to preserve completed trials even if a later trial fails")
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be positive")
    apk = args.apk.resolve()
    with (history_batch(args, SIZES, PACKAGE, MEASUREMENT_VERSION, summarize) as measure,
          stable_apk(apk) as app_digest, stable_apk(args.test_apk) as test_digest):
        require_local_adb()
        version = packaged_version(apk)
        require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version.name), "Expected the companion version.")
        device = Emulator()
        measure({"apkSha256": app_digest, "instrumentationSha256": test_digest,
                 "version": version.name, "versionCode": version.code},
                lambda: measurement_environment(device), lambda size: trial(device, apk, size, app_digest, test_digest))


if __name__ == "__main__":
    run_command(main)
