"""Cross-check the installed companion, three signed builds and a synthetic upgrade and recovery."""

import argparse
import os
import re
from pathlib import Path

from .android_package import PACKAGE
from .verification_report import read_job, run_gate, same_json

PASSED = {"format": 1, "package": PACKAGE, "stage": "complete", "outcome": "passed"}
ROLES = ("previous", "candidate", "recovery")


def require(condition):
    if not condition:
        raise ValueError("Missing or inconsistent upgrade evidence.")


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def source(job, fingerprints):
    require(job.get("runner") in ("local", "github-actions"))
    require(all(matches("[1-9][0-9]{0,19}", job.get(k)) for k in ("runId", "runAttempt")))
    revision, inputs = job.get("workflowRevision"), job.get("inputSha256")
    require(matches("[a-f0-9]{40}", revision) and isinstance(inputs, dict)
            and set(inputs) == {"package-lock.json", "constraints.txt", "build.gradle"}
            and all(matches("[a-f0-9]{64}", digest) for digest in inputs.values()))
    require(fingerprints.setdefault(revision, inputs) == inputs)
    return revision


def check_cut(cut, *, recovery):
    require(isinstance(cut, dict))
    size = cut.get("responseBytes")
    require(type(size) is int and size > 1)
    require(same_json(cut, {"format": 4, "full": False, "postedEntries": 1 if recovery else 2,
                            "postedFlags": 1, "postedDeletes": 0 if recovery else 1, "postedProfile": not recovery,
                            "profileAccepted": not recovery, "responseBytes": size, "deliveredBytes": size // 2}))


def check_database(recovery):
    require(isinstance(recovery, dict))
    times = {k: recovery.get(k) for k in ("restoreMs", "reconcileAndVerifyMs")}
    require(all(type(t) in (int, float) and t >= 0 for t in times.values()))
    require(same_json(recovery, times | {
        "outcome": "passed", "migrationStartsCompared": 2, "staleBackupRejected": True, "sourcesPreserved": True,
        "reports": 3, "flagged": 1, "deletions": 1, "preferences": 1, "receipts": 1, "cursors": 3,
        "changedReportsReconciled": 3,
    }))


def verify(summary, directory, expected_signer):
    summary["stage"] = "signer"
    signer = expected_signer.strip().replace(":", "").lower()
    require(matches("[0-9a-f]{64}", signer))
    digests, builds, revisions, fingerprints = {}, {}, {}, {}
    predecessor = {}
    for role in ROLES:
        summary["stage"] = role
        job = read_job(directory / f"{role}.json", PASSED | predecessor | {
            "environment": "apk", "signerSha256": signer,
        }, digests=digests)
        revisions[role] = source(job, fingerprints)
        require(type(job.get("glassesConfigurationVerified")) is bool)
        if role == "previous":
            require("previousApkSha256" not in job and "previousVersionCode" not in job)
        else:
            require(job["glassesConfigurationVerified"])
        code, digest = job.get("versionCode"), job.get("apkSha256")
        require(type(code) is int and predecessor.get("previousVersionCode", 0) < code < 2**31)
        require(matches("[0-9a-f]{64}", digest) and matches(r"[0-9]+\.[0-9]+\.[0-9]+", job.get("version")))
        require(all(b["apkSha256"] != digest for b in builds.values()))
        builds[role] = {k: job[k] for k in ("apkSha256", "signerSha256", "version", "versionCode")}
        predecessor = {"previousApkSha256": digest, "previousVersionCode": code}

    summary["stage"] = "installed"
    previous = builds["previous"]
    installed = read_job(directory / "installed.json", {
        "format": 1, "scope": "selected-device-current-user", "signer": "matched-reference-apk",
        "signerHistory": "unverified", "comparison": "higher", "candidateCode": builds["candidate"]["versionCode"],
        "previousApk": {"comparison": "exact-match", "package": PACKAGE, "versionCode": previous["versionCode"],
                        "apkSha256": previous["apkSha256"], "signerSha256": signer},
    }, digests=digests)
    require(isinstance(installed.get("packages"), dict) and same_json(installed["packages"].get(PACKAGE), {
        "state": "installed", "versionCode": previous["versionCode"],
    }))

    summary["stage"] = "rehearsal"
    rehearsal = read_job(directory / "rehearsal.json", PASSED | {
        "environment": "emulator", "syntheticRecords": True, "glassesConfigurationVerified": True, "builds": builds,
        "pendingAfterUpgrade": 4, "candidateReconnects": 2, "pendingAfterRecoveryInstall": 1, "recoveryReconnects": 2,
        "finalDatabase": {"outcome": "passed", "cursors": 4, "receipts": 1, "changedReports": 1},
        "finalState": {"reports": 3, "flagged": 2, "deleted": 1, "profileRevision": 1,
                       "pending": 0, "recoveryCursorAdvance": 1},
    }, digests=digests)
    revisions["rehearsal"] = source(rehearsal, fingerprints)
    require(type(rehearsal.get("androidApi")) is int and 29 <= rehearsal["androidApi"] <= 999)
    require(rehearsal.get("abi") in ("arm64-v8a", "x86_64", "armeabi-v7a", "x86"))
    check_cut(rehearsal.get("candidateCut"), recovery=False)
    check_cut(rehearsal.get("recoveryCut"), recovery=True)
    check_database(rehearsal.get("databaseRecovery"))
    summary.update(scope="synthetic-emulator-rehearsal", package=PACKAGE, signerHistory="unverified",
                   builds=builds, revisions=revisions, evidenceSha256=digests, finalState=rehearsal["finalState"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("directory", type=Path, help="directory containing the five JSON reports")
    parser.add_argument("--expected-sha256", default=os.getenv("EDULENS_RELEASE_CERT_SHA256", ""),
                        help="independently trusted signing certificate SHA-256")
    parser.add_argument("--report", type=Path, help="new file for the combined verification result")
    args = parser.parse_args(argv)
    return run_gate(args.report, "upgrade", lambda result: verify(result, args.directory, args.expected_sha256))


if __name__ == "__main__":
    raise SystemExit(main())
