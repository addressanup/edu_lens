"""Check both complete history measurements against the companion build from the same run."""

import argparse
import re
from pathlib import Path

from . import android_history, packaged_performance
from .android_checks import TEST_PACKAGE
from .android_package import PACKAGE, declared_version
from .verification_report import read_job, run_gate, same_json
from .verify_matrix import passed_job_fields, read_android_job, require

SIZES = android_history.SIZES
NATIVE_RANGES = ("coldRestoreMs", "firstNativeReportMs", "peakSampledPssKiB", "unchangedSyncMs",
                 "oneReportSyncMs", "retryAfterRestartMs", "retryFullRestoreMs")


def check_settings(settings, companion):
    keys = {"androidApi", "abi", "model", "renderer", "onlineCpus", "memoryKiB", "densityDpi", "displayPixels", "scales"}
    require(isinstance(settings, dict) and settings.keys() == keys)
    require(same_json(settings["androidApi"], companion["androidApi"]) and settings["abi"] == companion["abi"])
    require(settings["renderer"] in ("swiftshader", "software-other", "host-accelerated"))
    require(isinstance(settings["model"], str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.()+-]{0,95}", settings["model"]))
    require(isinstance(settings["displayPixels"], str) and re.fullmatch(r"[1-9][0-9]*x[1-9][0-9]*", settings["displayPixels"]))
    require(all(type(settings[key]) is int and settings[key] > 0 for key in ("onlineCpus", "memoryKiB", "densityDpi")))
    require(settings["onlineCpus"] <= 999)
    scales = settings["scales"]
    require(isinstance(scales, dict) and scales.keys() == {
        "font_scale", "window_animation_scale", "transition_animation_scale", "animator_duration_scale"})
    require(all(value is None or type(value) is float and 0 <= value < 10_000 for value in scales.values()))


def read_measurement(path, expected, digests):
    record = read_job(path, expected, limit=8 * 1024 * 1024, digests=digests)
    require(record.keys() == expected.keys() | {"emulator", "sizes", "runsPerSize"})
    require(type(record["runsPerSize"]) is int and record["runsPerSize"] >= 3)
    require(isinstance(record["sizes"], dict) and record["sizes"].keys() == {str(size) for size in SIZES})
    return record


def checked_size(record, size, measurement):
    group = record["sizes"][str(size)]
    require(isinstance(group, dict))
    trials = group.get("trials")
    require(isinstance(trials, list) and len(trials) == record["runsPerSize"])
    try:
        for trial in trials:
            measurement.check_metrics(trial, size)
        result = measurement.summarize(trials)
    except ArithmeticError:
        raise ValueError("Unrepresentable history measurement.") from None
    require(same_json(group, result))
    return result


def verify(summary, companion_path, native_path, packaged_path):
    summary["stage"] = "companion"
    common = passed_job_fields(summary)
    digests = {}
    companion = read_android_job(companion_path, common, PACKAGE, declared_version(), digests=digests)
    sources = {"companion": digests.pop(companion_path.name)}
    measurements = common | {
        "environment": "emulator", "requestedSizes": list(SIZES), "sdk": str(companion["androidApi"]),
        "abi": companion["abi"], "instrumentationSha256": companion["instrumentationSha256"],
    }

    summary["stage"] = "native-history"
    native = read_measurement(native_path, measurements | {"package": TEST_PACKAGE, "measurementVersion": 2}, digests)
    sources["nativeHistory"] = digests.pop(native_path.name)
    check_settings(native["emulator"], companion)

    summary["stage"] = "packaged-history"
    release = {key: companion[key] for key in ("package", "version", "versionCode", "apkSha256")}
    packaged = read_measurement(packaged_path, measurements | release | {
        "measurementVersion": packaged_performance.MEASUREMENT_VERSION, "emulator": native["emulator"],
        "runsPerSize": native["runsPerSize"]}, digests)
    sources["packagedHistory"] = digests.pop(packaged_path.name)

    sizes = {}
    for size in SIZES:
        summary["stage"] = "native-history"
        journal = checked_size(native, size, android_history)
        summary["stage"] = "packaged-history"
        ui = checked_size(packaged, size, packaged_performance)
        sizes[str(size)] = {
            "native": {key: journal["summary"][key] for key in NATIVE_RANGES},
            "packaged": {key: ui["summary"][key] for key in ("firstReportMs", "historyMs")},
            **{key: journal[key] for key in ("interruptedResponses", "successfulRetries")},
            **{key: ui[key] for key in ("verifiedSwipes", "frames", "jankyFrames", "jankyPercent")},
        }

    totals = {key: sum(result[key] for result in sizes.values()) for key in (
        "interruptedResponses", "successfulRetries", "verifiedSwipes", "frames", "jankyFrames")}
    totals["jankyPercent"] = round(100 * totals["jankyFrames"] / totals["frames"], 2)
    summary.update(release, instrumentationSha256=companion["instrumentationSha256"], evidenceSha256=sources,
                   androidApi=companion["androidApi"], abi=companion["abi"], renderer=native["emulator"]["renderer"],
                   runsPerSize=native["runsPerSize"], sizes=sizes, totals=totals)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("companion", type=Path, help="complete companion Android job")
    parser.add_argument("native", type=Path, help="native journal measurement")
    parser.add_argument("packaged", type=Path, help="packaged app measurement")
    parser.add_argument("--report", type=Path, help="new summary file outside the checkout")
    args = parser.parse_args(argv)
    return run_gate(args.report, "emulator-history", lambda summary: verify(summary, args.companion, args.native, args.packaged))


if __name__ == "__main__":
    raise SystemExit(main())
