"""Recheck the original evidence for one adult rehearsal configuration, entirely offline."""

import os
import re
import subprocess
from datetime import UTC, datetime, timedelta

from . import (
    compare_device_trials,
    eval_compare,
    review_curriculum,
    review_methods,
    review_safety,
    verification_report,
    verify_android_signer,
    verify_matrix,
    verify_upgrade,
)
from .android_package import MOBILE, PACKAGE, PHONE_PACKAGE, stable_apk
from .eval_evidence import fingerprint
from .verification_report import read_job, same_json

APPS = ("companion", "phone-only", "distribution")
MODES = ("phone", "glasses")
ACCESSIBILITY = ("standard", "large-text", "talkback", "talkback-large-text")
MODELS = ("local-practice", *verify_matrix.MODELS)
BAD_EVIDENCE = (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, RuntimeError, subprocess.SubprocessError)
REVIEWS = {"curriculum": review_curriculum.compare, "method": review_methods.compare, "safety": review_safety.evaluate}
REQUIRED = (*REVIEWS, "device", "tutor", "upgrade")


def require(condition):
    if not condition:
        raise ValueError("The evidence is incomplete or is for a different configuration.")


def identify(jobs, apk, *, app, mode, model, accessibility):
    """Rebuild the six-job summary. A local rehearsal APK must match the one in those jobs."""
    require(app in APPS and mode in MODES and model in MODELS and accessibility in ACCESSIBILITY)
    require(app != "phone-only" or mode == "phone")
    require(not jobs.is_symlink() and not apk.is_symlink() and apk.is_file())
    identity = verification_report.checkout()
    require(identity)
    inputs = verification_report.inputs(MOBILE)
    matrix = {"format": 1, **identity, "inputSha256": inputs}
    verify_matrix.verify(matrix, jobs)
    package = PHONE_PACKAGE if app == "phone-only" else PACKAGE
    signer = None
    with stable_apk(apk) as digest:
        if app == "distribution":
            signer, _, signed_digest = verify_android_signer.check_distribution(
                apk, os.getenv("EDULENS_RELEASE_CERT_SHA256", ""), glasses=True)
            require(signed_digest == digest)
        else:
            require(matrix["android"][package]["apkSha256"] == digest)
        require(verification_report.checkout() == identity and verification_report.inputs(MOBILE) == inputs)
    return {"format": 1, "app": app, "mode": mode, "model": model, "accessibility": accessibility,
            "package": package, "version": matrix["version"], "versionCode": matrix["versionCode"],
            "apkSha256": digest, "signerSha256": signer, "sourceRevision": identity["workflowRevision"],
            "serverRevision": identity["workflowRevision"], "recordSchema": 2, "syncFormat": 4,
            "inputs": inputs, "runner": identity["runner"], "verificationSha256": fingerprint(matrix)}


def verify_packet(packet, jobs, apk):
    """Recheck the original jobs and selected build before a session or a decision."""
    require(not packet.is_symlink())
    candidate = read_job(packet / "candidate.json", {"format": 1})
    uid = candidate["rehearsalId"]
    created = candidate["preparedAtUtc"]
    prepared = datetime.fromisoformat(created)
    require(prepared <= datetime.now(UTC) and prepared.astimezone(UTC).isoformat(timespec="seconds") == created)
    require(isinstance(uid, str) and re.fullmatch("[0-9a-f]{32}", uid))
    selectors = {k: candidate[k] for k in ("app", "mode", "model", "accessibility")}
    checked = identify(jobs, apk, **selectors)
    require(same_json(candidate, checked | {"rehearsalId": uid, "preparedAtUtc": created}))
    return candidate


def _review(path, subject):
    # Run the original comparison, not a summary or the engineering baseline.
    form = read_job(path, {}, limit=1024 * 1024)
    result = REVIEWS[subject](form)
    require(result["status"] == "reviewed cases agree" and result["reviewSha256"] == fingerprint(form))
    return result["reviewSha256"]


def _model(path, candidate):
    result = eval_compare.compare(path)
    require(result["status"] == "compared" and result["environment"] == "live")
    latest = result["models"][candidate["model"]]
    require(latest["latestStatus"] == "qualified" and latest["usageComplete"] is True)
    return fingerprint(result)


def _upgrade(path, candidate):
    require(candidate["app"] == "distribution")
    result = {}
    verify_upgrade.verify(result, path, candidate["signerSha256"])
    require(result["revisions"]["candidate"] == candidate["sourceRevision"])
    require(result["builds"]["candidate"] == {k: candidate[k] for k in ("version", "versionCode", "apkSha256", "signerSha256")})
    require(result["revisions"]["rehearsal"] == candidate["serverRevision"])
    digests = {}
    for job in ("candidate.json", "rehearsal.json"):
        read_job(path / job, {"inputSha256": candidate["inputs"], "workflowRevision": candidate["sourceRevision"]},
                 digests=digests)
        require(digests[job] == result["evidenceSha256"][job])
    return fingerprint(result)


def _device(path, candidate, setup=None):
    """Compare all supplied workloads; one passing trial cannot conceal a failed interruption."""
    results = {}
    captures = []
    device = None
    for task in path.iterdir():
        require(not task.is_symlink() and task.is_dir())
        report = compare_device_trials.compare(task / "protocol.json", task / "baseline", task / "candidate",
                                               captures=captures)
        require(report["task"] == task.name and report["mode"] == candidate["mode"])
        require(report.get("accessibility") == candidate["accessibility"])
        if setup is not None:
            require(all(report.get(key) and report[key] == setup[key] for key in ("audioRoute", "connection")))
        scope = {"phone-only": "phone-only-local", "distribution": "dual-mode-distribution"}
        require(report["candidateBudget"] == "within" and report["scope"] == scope[candidate["app"]])
        require(report["signerSha256"] == candidate["signerSha256"])
        build = report["candidate"]
        require(all(build[k] == candidate[k] for k in ("apkSha256", "serverRevision", "versionCode"))
                and build["versionName"] == candidate["version"])
        if device is None:
            device = report["device"]
        require(report["device"] == device)
        results[task.name] = fingerprint(report)
    require({"lesson", "interruption", "history"} <= results.keys())
    compare_device_trials.check_pair(captures)
    now = datetime.now(UTC)
    require(all(datetime.fromisoformat(c.startedUtc) + timedelta(seconds=c.elapsedSeconds) <= now for c in captures))
    return fingerprint({"comparisons": results, "captures": sorted(fingerprint(c.model_dump()) for c in captures)})


def collect(directory, candidate, setup=None):
    """Return only fixed labels and digests. Never echo reviewer text, device names or paths."""
    checks = {name: (name + "-review.json", lambda p, name=name: _review(p, name)) for name in REVIEWS}
    checks.update(device=("device", lambda p: _device(p, candidate, setup)),
                  tutor=("attempts", lambda p: _model(p, candidate)),
                  upgrade=("upgrade", lambda p: _upgrade(p, candidate)))
    results = {}
    for name, (relative, check) in checks.items():
        try:
            path = directory / relative
            require(not directory.is_symlink() and not path.is_symlink())
            if not path.exists():
                results[name] = {"status": "missing"}
            else:
                results[name] = {"status": "verified", "sha256": check(path)}
        except BAD_EVIDENCE:
            results[name] = {"status": "blocked"}
    return results
