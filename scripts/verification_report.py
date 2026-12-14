"""Keep a small verification result, including which stage stopped a failed run."""
import hashlib
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from contextlib import nullcontext

import httpx

from .local_server import ROOT


def inputs(mobile):
    files = [mobile / "package-lock.json", mobile.parent / "constraints.txt",
             mobile / "modules/edulens-glasses/android/build.gradle"]
    return {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in files}


def same_json(left, right):
    """Compare the whole payload, including boolean vs integer vs float field types."""
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


def read_job(path, expected, *, digests=None, limit=16384):
    """Read a small verification file without accepting repeated fields or ambiguous numbers."""
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Repeated field in a verification report.")
        return result

    if not path.is_file() or path.is_symlink() or path.stat().st_size > limit:
        raise ValueError("Expected a regular verification report.")
    try:
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("Oversized verification report.")
        record = json.loads(raw, object_pairs_hook=unique)
        json.dumps(record, allow_nan=False)
    except (ValueError, RecursionError):
        raise ValueError("Invalid verification report.") from None
    if not isinstance(record, dict) or any(k not in record or not same_json(record[k], v) for k, v in expected.items()):
        raise ValueError("Missing or inconsistent verification result.")
    if digests is not None:
        digests[path.name] = hashlib.sha256(raw).hexdigest()
    return record


def checkout():
    """Only label a matrix run when the checkout matches the revision being tested."""
    hosted = os.getenv("GITHUB_ACTIONS") == "true"
    run = os.getenv("GITHUB_RUN_ID" if hosted else "EDULENS_LOCAL_RUN", "")
    if not hosted and not run:
        return {}  # Ordinary development checks may use a dirty tree or an unpacked archive.
    attempt = os.getenv("GITHUB_RUN_ATTEMPT", "") if hosted else "1"
    if not all(re.fullmatch(r"[1-9][0-9]{0,19}", value) for value in (run, attempt)):
        raise ValueError("Invalid verification run or attempt.")

    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()

    revision = git("rev-parse", "--verify", "HEAD")
    if not re.fullmatch(r"[a-f0-9]{40}", revision) or (hosted and revision != os.getenv("GITHUB_SHA")):
        raise ValueError("Unexpected checkout revision.")
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("Matrix checks require a clean checkout. Save reports outside it.")
    return {"runner": "github-actions" if hosted else "local", "workflowRevision": revision,
            "runId": run, "runAttempt": attempt}


def run_gate(path, environment, check):
    result = {"format": 1, "environment": environment, "outcome": "failed", "stage": "startup"}
    try:
        with (path.open("x", encoding="utf-8") if path else nullcontext(sys.stdout)) as report:
            try:
                result["stage"] = "checkout"
                identity = checkout()
                result.update(identity)
                result["inputSha256"] = inputs(ROOT / "mobile")
                check(result)
                result["stage"] = "final-check"
                if checkout() != identity or result["inputSha256"] != inputs(ROOT / "mobile"):
                    raise ValueError("Dependency files changed during the run.")
                result.update(outcome="passed", stage="complete")
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError,
                    httpx.HTTPError, ET.ParseError, KeyboardInterrupt):
                # ADB failures, HTTP errors, raw reports and UI dumps may include private values.
                print(f"Verification stopped during {result['stage']}.", file=sys.stderr)
                return 1
            finally:
                json.dump(result, report, indent=2)
                report.write("\n")
    except OSError:
        print("Use a fresh, writable verification report path.", file=sys.stderr)
        return 1
    return 0
