"""Compare two complete sets of physical Android measurements under one frozen protocol."""

import argparse
import json
import math
import re
import statistics
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from .android_device_check import MAX_SAMPLE_INTERVALS, SAMPLE_PERIOD_SECONDS
from .android_package import PACKAGE, PHONE_PACKAGE
from .device_protocol import Protocol, StrictRecord, binding, read_record

Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
Percentage = Annotated[float, Field(ge=0, le=100)]
Count = Annotated[int, Field(ge=0, le=2**63 - 1)]


class Reading(StrictRecord):
    batteryPercent: Percentage
    batteryTemperatureC: float = Field(ge=-50, le=150)
    batteryStatus: Literal["charging", "discharging", "not charging", "full"]
    appPssKiB: int = Field(gt=0, le=2**40)


class Device(StrictRecord):
    model: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 ._+()-]{0,95}$")
    androidApi: int = Field(ge=29, le=999)
    abi: Literal["arm64-v8a", "armeabi-v7a", "x86", "x86_64", "riscv64"]


class Trial(StrictRecord):
    protocolSha256: Digest
    serverRevision: str = Field(pattern="^[0-9a-f]{40}$")
    task: str
    mode: str
    repetitions: int
    seconds: int


class Capture(StrictRecord):
    format: int
    captureId: str = Field(pattern="^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
    startedUtc: str = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
    device: Device
    scope: Literal["phone-only-local", "dual-mode-distribution"]
    package: str
    versionName: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$", max_length=32)
    versionCode: int = Field(gt=0, le=2**31 - 1)
    apkSha256: Digest
    signerSha256: Digest | None
    trial: Trial
    before: Reading
    after: Reading
    sampleCount: int = Field(ge=2, le=MAX_SAMPLE_INTERVALS + 1)
    peakAppPssKiB: int = Field(gt=0, le=2**40)
    requestedSeconds: int
    elapsedSeconds: float
    renderedFrames: Count
    jankyFrames: Count
    jankyPercent: Percentage | None

    def validate_run(self, expected):
        if (self.format != 2 or self.trial.model_dump(exclude={"serverRevision"}) != expected
                or self.requestedSeconds != expected["seconds"]):
            raise ValueError("The capture does not match the workload.")
        local = self.scope == "phone-only-local"
        if (self.package != (PHONE_PACKAGE if local else PACKAGE) or (self.signerSha256 is None) != local
                or (local and self.trial.mode != "phone")
                or re.search("goldfish|ranchu|cuttlefish|qemu|emulator|gphone|genymotion|vbox|virtual|^sdk|^unknown$",
                             self.device.model, re.IGNORECASE)):
            raise ValueError("Unexpected build or target.")
        expected_percent = round(100 * self.jankyFrames / self.renderedFrames, 2) if self.renderedFrames else None
        endpoints = max(self.before.appPssKiB, self.after.appPssKiB)
        if (self.jankyFrames > self.renderedFrames or self.jankyPercent != expected_percent
                or self.peakAppPssKiB < endpoints or (self.sampleCount == 2 and self.peakAppPssKiB != endpoints)
                or self.elapsedSeconds < self.requestedSeconds
                or self.sampleCount > 1 + math.ceil(self.requestedSeconds / SAMPLE_PERIOD_SECONDS)):
            raise ValueError("Inconsistent measurement.")

    def build(self):
        return {"apkSha256": self.apkSha256, "serverRevision": self.trial.serverRevision,
                "versionCode": self.versionCode, "versionName": self.versionName}


def read_batch(directory, expected):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Invalid capture directory.")
    paths = list(directory.iterdir())
    if len(paths) != expected["repetitions"] or any(path.suffix != ".json" for path in paths):
        raise ValueError("Use a dedicated directory with all planned captures.")
    runs = []
    for path in paths:
        run, _ = read_record(path, Capture)
        run.validate_run(expected)
        if runs and run.build() != runs[0].build():
            raise ValueError("Mixed builds.")
        runs.append(run)
    return runs


def check_pair(runs):
    first = runs[0]
    if len({r.captureId for r in runs}) != len(runs):
        raise ValueError("Repeated capture.")
    last_end = None
    for run in sorted(runs, key=lambda r: r.startedUtc):
        if (run.device, run.scope, run.signerSha256) != (first.device, first.scope, first.signerSha256):
            raise ValueError("Mismatched hardware, package or signing identity.")
        start = datetime.fromisoformat(run.startedUtc)
        if last_end is not None and start < last_end:
            raise ValueError("Overlapping observations on the same handset.")
        last_end = start + timedelta(seconds=run.elapsedSeconds)


def spread(values):
    return {"min": min(values), "median": statistics.median(values), "max": max(values)}


def summarize(runs, protocol):
    frames = sum(r.renderedFrames for r in runs)
    janky = sum(r.jankyFrames for r in runs)
    memory_limit = protocol.maxPeakAppPssKiB
    frame_limit = protocol.maxJankyPercent
    peaks = [r.peakAppPssKiB for r in runs]
    violations = {}
    if memory_limit is not None:
        violations["memory"] = sum(p > memory_limit for p in peaks)
    if frame_limit is not None:
        # Test every observation before rounding. A quiet screen cannot establish smooth scrolling.
        numerator, denominator = Decimal(str(frame_limit)).as_integer_ratio()
        violations["frames"] = sum(100 * r.jankyFrames * denominator > numerator * r.renderedFrames for r in runs)
    quiet = sum(r.renderedFrames == 0 for r in runs)
    samples = 1 + min(MAX_SAMPLE_INTERVALS, math.ceil(protocol.seconds / SAMPLE_PERIOD_SECONDS))
    return {**runs[0].build(), "runs": len(runs), "elapsedSeconds": spread([r.elapsedSeconds for r in runs]),
            "sampleCount": spread([r.sampleCount for r in runs]), "peakAppPssKiB": spread(peaks),
            "renderedFrames": frames, "jankyFrames": janky, "runsWithoutFrames": quiet,
            "pooledJankyPercent": round(100 * janky / frames, 2) if frames else None,
            "runsWithSkippedSamples": sum(r.sampleCount < samples for r in runs), "budgetMisses": violations}


def compare(protocol_path, baseline, candidate, *, captures=None):
    plan, digest = read_record(protocol_path, Protocol)
    expected = binding(plan, digest)
    old, new = (read_batch(folder, expected) for folder in (baseline, candidate))
    check_pair(old + new)
    if old[0].apkSha256 == new[0].apkSha256:
        if (old[0].versionCode, old[0].versionName) != (new[0].versionCode, new[0].versionName):
            raise ValueError("Conflicting versions for the same app.")
        if old[0].trial.serverRevision == new[0].trial.serverRevision:
            raise ValueError("Expected distinct builds or server revisions.")
    prior, current = summarize(old, plan), summarize(new, plan)
    misses = current["budgetMisses"]
    if any(misses.values()):
        status = "exceeded"
    elif any((plan.maxJankyPercent is not None and batch["runsWithoutFrames"]) or
             (plan.maxPeakAppPssKiB is not None and batch["runsWithSkippedSamples"]) for batch in (prior, current)):
        status = "incomplete"
    else:
        status = "within" if misses else "unbudgeted"
    if captures is not None:
        captures.extend(old + new)
    # The original protocol digest binds these settings without copying the private setup notes.
    settings = plan.model_dump(include={"accessibility", "audioRoute", "connection"}, exclude_none=True)
    return {"format": 1, "scope": new[0].scope, "signerSha256": new[0].signerSha256, **expected, **settings,
            "device": new[0].device.model_dump(),
            "limits": plan.model_dump(include={"maxPeakAppPssKiB", "maxJankyPercent"}),
            "baseline": prior, "candidate": current, "candidateBudget": status,
            "medianPeakChangeKiB": current["peakAppPssKiB"]["median"] - prior["peakAppPssKiB"]["median"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = compare(args.protocol, args.baseline, args.candidate)
    except (OSError, ValueError, OverflowError):
        print("Comparison blocked. Check the protocol, capture counts, builds, device and time windows.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return int(result["candidateBudget"] in {"exceeded", "incomplete"})


if __name__ == "__main__":
    sys.exit(main())
