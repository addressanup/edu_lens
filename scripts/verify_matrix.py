"""Combine the six jobs from a single clean checkout and verification attempt."""

import argparse
import re
from itertools import product
from pathlib import Path

from . import verify_practice
from .android_package import (
    PACKAGE,
    PHONE_PACKAGE,
    declared_version,
)
from .practice_assets import practice_asset_counts
from .verification_report import read_job, run_gate
from .verify_android import HANDOFF, expected_totals

PYTHONS = ("3.11", "3.12")
MODELS = ("gpt-realtime-2.1", "gpt-realtime-2.1-mini")
# Preserve the known passing suite even if the same tests go missing from all four jobs.
BASELINE = {"pytestTests": 2713, "jestTests": 43, "jestSuites": 2}


def require(condition):
    if not condition:
        raise ValueError("Missing, inconsistent or unsuccessful verification result.")


def read_android_job(path, common, package, version, *, digests=None):
    job = read_job(path, common | {
        "environment": "emulator", "package": package, "version": version.name, "versionCode": version.code,
        "androidApi": 35, "builtHere": True, "lintWarnings": 0, "lintErrors": 0,
        "lesson": "passed", "history": "passed", "practice": "passed",
        "executions": expected_totals(package == PHONE_PACKAGE),
        "privacyNotice": "opened-and-closed", "handoff": HANDOFF, "practiceResult": verify_practice.EXPECTED,
        "practiceAssets": practice_asset_counts(),
    }, digests=digests)
    require(job.get("speech") in ("denied-and-retried", "unavailable-typed"))
    abis = ("x86_64",) if common["runner"] == "github-actions" else ("arm64-v8a", "x86_64")
    require(job.get("abi") in abis)
    for field in ("apkSha256", "instrumentationSha256"):
        require(isinstance(job.get(field), str) and re.fullmatch("[0-9a-f]{64}", job[field]))
    require(job["apkSha256"] != job["instrumentationSha256"])
    return job


def passed_job_fields(summary):
    require("runner" in summary)
    common = {key: summary[key] for key in ("format", "runner", "workflowRevision", "runId", "runAttempt", "inputSha256")}
    return common | {"stage": "complete", "outcome": "passed"}


def verify(summary, directory):
    summary["stage"] = "matrix"
    common = passed_job_fields(summary)
    attempt = summary["runAttempt"]
    fast = {f"fast-{python}-{model}": (python, model) for python, model in product(PYTHONS, MODELS)}
    android = {"android-companion": PACKAGE, "android-phone": PHONE_PACKAGE}
    slots = {name: directory / f"{name}-{attempt}" for name in (*fast, *android)}
    require(set(directory.iterdir()) == set(slots.values()))
    for name, folder in slots.items():
        require(not folder.is_symlink() and list(folder.iterdir()) == [folder / (name.split("-")[0] + ".json")])

    counts = None
    interpreters = {}
    for name, (python, model) in fast.items():
        summary["stage"] = name
        job = read_job(slots[name] / "fast.json", common | {"environment": "simulated", "model": model})
        version = job.get("python")
        require(isinstance(version, str) and re.fullmatch(re.escape(python) + r"\.[0-9]{1,5}", version))
        require(interpreters.setdefault(python, version) == version)
        require(all(type(job.get(key)) is int and minimum <= job[key] <= 10**7 for key, minimum in BASELINE.items()))
        observed = {key: job[key] for key in BASELINE}
        require(counts is None or counts == observed)
        counts = observed
    summary.update(fastJobs=len(fast), python=interpreters, models=list(MODELS), testsPerJob=counts)

    summary["stage"] = "version"
    version = declared_version()
    builds = {}
    digests = set()
    for name, package in android.items():
        summary["stage"] = name
        job = read_android_job(slots[name] / "android.json", common, package, version)
        artifacts = {job["apkSha256"], job["instrumentationSha256"]}
        require(digests.isdisjoint(artifacts))
        digests.update(artifacts)
        builds[package] = {key: job[key] for key in ("abi", "speech", "apkSha256", "instrumentationSha256",
                                                     "privacyNotice", "handoff", "practiceResult", "practiceAssets")}
        builds[package]["executions"] = sum(job["executions"].values())
    require(builds[PACKAGE]["abi"] == builds[PHONE_PACKAGE]["abi"])
    summary.update(version=version.name, versionCode=version.code, android=builds)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="the six downloaded job artifact folders")
    parser.add_argument("--report", type=Path, help="new JSON file outside the checkout and input directory")
    args = parser.parse_args(argv)
    return run_gate(args.report, "matrix", lambda result: verify(result, args.directory))


if __name__ == "__main__":
    raise SystemExit(main())
