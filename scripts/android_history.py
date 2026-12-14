"""Measure the native Android journal on an explicitly selected disposable emulator."""

import argparse
import hashlib
import json
import math
import re
import secrets
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing, contextmanager, nullcontext
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

if __package__:
    from .android_checks import RUNNER, TEST_APK, TEST_PACKAGE, Emulator
    from .android_package import MOBILE, installed_bytes, stable_apk
    from .history_batch import history_batch, history_step, read_metrics, run_command
    from .local_server import local_server
else:
    from android_checks import RUNNER, TEST_APK, TEST_PACKAGE, Emulator
    from android_package import MOBILE, installed_bytes, stable_apk
    from history_batch import history_batch, history_step, read_metrics, run_command
    from local_server import ROOT, local_server
    sys.path.insert(0, str(ROOT))

from scripts.rehearsal_server import require_local_adb
from scripts.verification_report import checkout, inputs
from src.api import record_store

SIZES = (100, 1000, 2500)
# The original ARM64 artifact recorded in docs/ANDROID_HISTORY.md predates APK selection.
PHASE2_SHA256 = "fa4d9e01f52856e57bdbc08e5598bdec527b856146f939f0f0e79e2c0294b52c"
CLASS = "ai.edulens.glasses.HistoryExperimentTest"
COLD = "coldRestoreAndQueueInterruptedWrite"
RESTART = "restartAndRetryInterruptedRestore"
ENDPOINT = "/api/v1/learning-record/sync"
PHASE2_METRICS = {
    COLD: {"coldRestoreMs", "firstNativeReportMs", "baselinePssKiB", "peakSampledPssKiB",
           "peakSampledJavaHeapBytes", "memorySamples", "unchangedSyncMs", "oneReportSyncMs"},
    RESTART: {"retryAfterRestartMs", "retryFullRestoreMs"},
}
METRICS = PHASE2_METRICS | {COLD: PHASE2_METRICS[COLD] | {
    "oneReportLocalSaveMs", "oneReportRefreshMs", "coldIndexMs", "coldIndexRebuilds", "coldApplyMs", "coldCommitMs",
    "oneReportIndexMs", "oneReportIndexRebuilds", "oneReportApplyMs", "oneReportCommitMs",
}}


def _graphics_renderer(device):
    """Keep only the observed GLES backend class, omitting the driver and host GPU names."""
    try:
        value = device.run("shell", "dumpsys SurfaceFlinger | sed -n '/^[[:space:]]*GLES:/p'")
    except (OSError, RuntimeError, subprocess.SubprocessError):
        raise RuntimeError("Could not read the emulator graphics configuration.") from None
    # SurfaceFlinger reports GLES vendor, renderer, version. Some renderer names
    # contain commas. Ignore missing, conflicting or unfamiliar descriptions.
    match = re.fullmatch(r"GLES:\s*[^,\r\n]+,\s*([^\r\n]+),\s*OpenGL ES [0-9][^\r\n]*", value.strip())
    if not match:
        return "unknown"
    renderer = match[1].lower()
    if re.search(r"\bswiftshader\b", renderer):
        return "swiftshader"
    if re.search(r"\b(llvmpipe|softpipe|lavapipe|software rasterizer|microsoft basic render driver)\b", renderer):
        return "software-other"
    # A virtual GPU, ANGLE or a vendor name alone does not identify acceleration.
    if re.match(r"android emulator opengl es translator \((?:apple m[1-9][0-9]*|nvidia (?:geforce|quadro|rtx)"
                r"|(?:amd|ati) radeon|intel(?:\(r\))? (?:iris|arc|hd graphics|uhd graphics))\b", renderer):
        return "host-accelerated"
    return "unknown"


def emulator_configuration(device):
    def prop(name):
        return device.run("shell", "getprop", name)

    def display(setting, pattern):
        values = device.run("shell", "wm", setting).splitlines()
        match = re.fullmatch(rf"Physical {setting}: ({pattern})", values[0]) if values else None
        if len(values) == 2 and match:
            match = re.fullmatch(rf"Override {setting}: ({pattern})", values[1])
        if not match or len(values) > 2:
            raise RuntimeError("Could not identify the emulator display settings.")
        return match[1]

    model, sdk, abi = (prop(key) for key in ("ro.product.model", "ro.build.version.sdk", "ro.product.cpu.abi"))
    if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 _.()+-]{0,95}", model) or not re.fullmatch(r"[1-9][0-9]{1,2}", sdk)
            or abi not in ("arm64-v8a", "armeabi-v7a", "x86", "x86_64")):
        raise RuntimeError("Could not identify the emulator model, API and ABI.")
    ram = re.fullmatch(r"MemTotal:\s+([1-9][0-9]*) kB", device.run("shell", "grep", "^MemTotal:", "/proc/meminfo"))
    processors = device.run("shell", "nproc")
    if not ram or not re.fullmatch(r"[1-9][0-9]{0,2}", processors):
        raise RuntimeError("Could not identify the emulator memory and processor count.")
    scales = {}
    for namespace, key in (("system", "font_scale"), ("global", "window_animation_scale"),
                           ("global", "transition_animation_scale"), ("global", "animator_duration_scale")):
        raw = device.run("shell", "settings", "get", namespace, key)
        if raw != "null" and not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,8})?", raw):
            raise RuntimeError("Could not identify the emulator text and animation settings.")
        scales[key] = None if raw == "null" else float(raw)
    return {"model": model, "androidApi": int(sdk), "abi": abi, "onlineCpus": int(processors),
            "memoryKiB": int(ram[1]), "displayPixels": display("size", r"[1-9][0-9]*x[1-9][0-9]*"),
            "densityDpi": int(display("density", r"[1-9][0-9]*")), "scales": scales,
            "renderer": _graphics_renderer(device)}


def measurement_environment(device):
    configuration = emulator_configuration(device)
    return {**checkout(), "inputSha256": inputs(MOBILE), "environment": "emulator", "emulator": configuration,
            "sdk": str(configuration["androidApi"]), "abi": configuration["abi"]}


def metric_range(values):
    return {"min": min(values), "median": statistics.median(values), "max": max(values)}


def _lesson(number):
    check = {"item": number % 15, "result": "matched", "reasoningStatus": "valid"}
    return {"started": 1_700_000_000_000 + number, "seconds": number + 10, "source": "glasses",
            "questions": 2, "answers": 1, "cues": 0, "practice": "equivalent_fractions",
            "guided": False, "check": check, "attempts": [check], "displayed": 0, "heard": 1}


def _seed(path, owner, size):
    with record_store.connection(path) as db, db:
        db.executemany("INSERT INTO practice(owner,lesson_id,started,entry,flagged,changed) VALUES(?,?,?,?,?,1)",
                       ((owner, str(UUID(int=i)), 1_700_000_000_000 + i, json.dumps(_lesson(i)), i % 10 == 0)
                        for i in range(1, size + 1)))


def _check_database(path, owner, size):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT lesson_id,entry,flagged FROM practice WHERE owner=?", (owner,)).fetchall()
        expected = {str(UUID(int=i)): (_lesson(i), (i <= size and i % 10 == 0) or i in (1, 3))
                    for i in range(1, size + 3) if i != 2}
        actual = {key: (json.loads(body), bool(flag)) for key, body, flag in rows if body is not None}
        if actual != expected or [key for key, body, _ in rows if body is None] != [str(UUID(int=2))]:
            raise RuntimeError("The final database disagrees with the expected reports, scores, flags or deletion.")
        profile = db.execute("SELECT revision,data FROM preferences WHERE owner=?", (owner,)).fetchone()
        receipts = db.execute("SELECT count(*) FROM profile_changes WHERE owner=?", (owner,)).fetchone()[0]
        expected_profile = {"revision": 1, "stage": "High school", "goal": "Review later",
                            "support": "Spoken only", "language": "English"}
        if not profile or profile[0] != 1 or json.loads(profile[1]) != expected_profile or receipts != 1:
            raise RuntimeError("The interrupted preference edit did not persist its exact settings and single receipt.")


@contextmanager
def _recorder(upstream, *, recovery_flag=False):
    """Pass requests to the product server, cutting selected replies only after commit."""
    exchanges = []
    cuts = set()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_POST(self):
            route = urlsplit(self.path)
            query = parse_qs(route.query)
            if route.path != ENDPOINT or query.get("format") != ["4"]:
                self.send_error(400)
                return
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            change = json.loads(raw)
            start = time.perf_counter()
            with closing(HTTPConnection(upstream, timeout=90)) as backend:
                backend.request("POST", self.path, raw, {"Content-Type": "application/json",
                                                        "Authorization": self.headers["Authorization"]})
                reply = backend.getresponse()
                data = reply.read()
            elapsed = (time.perf_counter() - start) * 1000
            state = json.loads(data)
            fault = None
            if reply.status == 200:
                if (recovery_flag and not cuts and not change.get("profile") and not change.get("removed")
                        and len(change.get("entries", [])) == len(change.get("flagged", [])) == 1):
                    fault = "recovery-flag"
                elif change.get("profile") and change.get("removed") and "write" not in cuts:
                    fault = "write"
                elif "since" not in query and change.get("flagged") and "restore" not in cuts:
                    fault = "restore"
            sent = len(data)
            if fault:
                cuts.add(fault)
                sent //= 2
            exchanges.append({"status": reply.status, "format": state.get("format"), "full": state.get("fullSnapshot"),
                              "postedEntries": len(change.get("entries", [])), "postedFlags": len(change.get("flagged", [])),
                              "postedDeletes": len(change.get("removed", [])), "postedProfile": bool(change.get("profile")),
                              "entries": len(state.get("entries", [])), "cursor": state.get("cursor"), "fault": fault,
                              "profileAccepted": state.get("profileAccepted"), "responseBytes": len(data),
                              "deliveredBytes": sent, "requestBytes": len(raw), "serverMs": elapsed})
            self.send_response(reply.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data[:sent])
            self.wfile.flush()
            self.close_connection = True

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as proxy:
        worker = threading.Thread(target=proxy.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"127.0.0.1:{proxy.server_port}", exchanges
        finally:
            proxy.shutdown()
            worker.join()


def _instrument(device, method, key, size, *, phase2_baseline=False):
    try:
        result = device.run("shell", "am", "instrument", "-w", "-r", "-e", "class", f"{CLASS}#{method}",
                            "-e", "syntheticKey", key, "-e", "historySize", str(size), RUNNER, timeout=300)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        # adb exceptions can include the original argument vector and disposable bearer.
        raise RuntimeError(f"Could not complete {method} for {size} reports.") from None
    codes = re.findall(r"^INSTRUMENTATION_STATUS_CODE: (-?\d+)\s*$", result, re.MULTILINE)
    classes = re.findall(r"^INSTRUMENTATION_STATUS: class=(\S+)", result, re.MULTILINE)
    cases = re.findall(r"^INSTRUMENTATION_STATUS: test=(\S+)", result, re.MULTILINE)
    terminal = re.findall(r"^INSTRUMENTATION_CODE: (-?\d+)\s*$", result, re.MULTILINE)
    if codes != ["1", "0"] or terminal != ["-1"] or classes != [CLASS, CLASS] or cases != [method, method]:
        raise RuntimeError(f"{method} did not finish successfully for {size} reports.")
    result = read_metrics(device.run("shell", "run-as", TEST_PACKAGE, "cat", "files/history-experiment.json"))
    schema = PHASE2_METRICS if phase2_baseline else METRICS
    if type(result.get("size")) is not int or result.pop("size") != size or set(result) != schema[method]:
        raise RuntimeError(f"{method} did not produce all measurements for {size} reports.")
    _check_device_metrics(result, method, phase2_baseline)
    return result


def _check_device_metrics(result, method, phase2_baseline):
    for name, value in result.items():
        if type(value) not in (int, float) or not 0 <= value < 2**63:
            raise RuntimeError(f"Invalid measurement for {name}.")
        if name.endswith(("KiB", "Bytes", "Samples")) and type(value) is not int:
            raise RuntimeError(f"Invalid memory measurement for {name}.")
    if any(result[name] <= 0 for name in PHASE2_METRICS[method]):
        raise RuntimeError("Missing restore, memory or sync measurement.")
    if method == COLD and (result["firstNativeReportMs"] < result["coldRestoreMs"]
                           or result["baselinePssKiB"] > result["peakSampledPssKiB"]):
        raise RuntimeError("Invalid cold restore timing or memory measurements.")
    if method == COLD and not phase2_baseline:
        boundaries = (("coldCommitMs", "coldApplyMs"), ("coldApplyMs", "coldRestoreMs"),
                      ("coldIndexMs", "coldRestoreMs"), ("oneReportCommitMs", "oneReportApplyMs"),
                      ("oneReportApplyMs", "oneReportRefreshMs"), ("oneReportIndexMs", "oneReportSyncMs"))
        if (any(result[inner] > result[outer] for inner, outer in boundaries)
                or not math.isclose(result["oneReportSyncMs"], result["oneReportLocalSaveMs"] + result["oneReportRefreshMs"],
                                    abs_tol=1e-6)
                or type(result["coldIndexRebuilds"]) is not int or result["coldIndexRebuilds"] < 1
                or type(result["oneReportIndexRebuilds"]) is not int or result["oneReportIndexRebuilds"] != 0):
            raise RuntimeError("Invalid journal timing boundaries or an unexpected warm index rebuild.")


def check_metrics(trial, size, *, phase2_baseline=False):
    """Check one complete trial, both from the live fixture and when replaying a saved result."""
    schema = PHASE2_METRICS if phase2_baseline else METRICS
    wire = {name + suffix for name in ("cold", "unchanged", "oneReport")
            for suffix in ("ResponseBytes", "RequestBytes", "LoopbackServerMs")}
    expected = schema[COLD] | schema[RESTART] | wire | {"interruptedResponses", "successfulRetries", "reportCount"}
    if not isinstance(trial, dict) or set(trial) != expected:
        raise RuntimeError("Incomplete native history trial.")
    for name, count in (("reportCount", size), ("interruptedResponses", 2), ("successfulRetries", 2)):
        if type(trial[name]) is not int or trial[name] != count:
            raise RuntimeError("Incorrect report or recovery count.")
    for method, fields in schema.items():
        _check_device_metrics({field: trial[field] for field in fields}, method, phase2_baseline)
    for key in wire:
        allowed = (int,) if key.endswith("Bytes") else (int, float)
        if type(trial[key]) not in allowed or not 0 < trial[key] < 2**63:
            raise RuntimeError("Invalid loopback timing or byte count.")
    if not trial["unchangedResponseBytes"] < trial["oneReportResponseBytes"] < trial["coldResponseBytes"]:
        raise RuntimeError("Unexpected incremental response size.")


def summarize(trials):
    return {"trials": trials, "completedTrials": len(trials),
            "summary": {name: metric_range([trial[name] for trial in trials]) for name in trials[0] if name != "reportCount"},
            "interruptedResponses": sum(t["interruptedResponses"] for t in trials),
            "successfulRetries": sum(t["successfulRetries"] for t in trials)}


def _check_wire(exchanges, size):
    expected = [(True, size, None), (False, 0, None), (False, 1, None), (False, 2, "write"),
                (False, 2, None), (False, 0, None), (True, size + 1, "restore"), (True, size + 1, None)]
    observed = [(entry["full"], entry["entries"], entry["fault"]) for entry in exchanges]
    if observed != expected or any(entry["status"] != 200 or entry["format"] != 4 for entry in exchanges):
        raise RuntimeError(f"Unexpected format-4 sync sequence for {size} reports: {observed}.")
    for entry in exchanges:
        sent = entry["responseBytes"] // 2 if entry["fault"] else entry["responseBytes"]
        if not sent or entry["deliveredBytes"] != sent:
            raise RuntimeError("The expected response interruption was not observed.")
    for first, retry in ((exchanges[3], exchanges[4]), (exchanges[6], exchanges[7])):
        if first["cursor"] != retry["cursor"]:
            raise RuntimeError("A retried mutation advanced the record cursor twice.")
    if not exchanges[3]["profileAccepted"] or not exchanges[4]["profileAccepted"]:
        raise RuntimeError("The interrupted preference change did not receive a successful retry acknowledgement.")
    return {"interruptedResponses": sum(entry["fault"] is not None for entry in exchanges),
            "successfulRetries": sum(previous["fault"] is not None and current["fault"] is None
                                     for previous, current in pairwise(exchanges))}


def run_trial(device, work, size, *, phase2_baseline=False):
    key = secrets.token_urlsafe(32)
    owner = hashlib.sha256(key.encode()).hexdigest()
    path = work / "history.sqlite3"
    _seed(path, owner, size)
    environment = {"OPENAI_API_KEY": "", "EDULENS_REALTIME_MODEL": "", "PYTHON_DOTENV_DISABLED": "1",
                   "EDULENS_RECORD_DB": str(path), "EDULENS_RECORD_KEY_HASHES": owner}
    device.clear_test_data()
    try:
        with local_server(**environment) as host, _recorder(host) as (address, exchanges), device.reverse(8000, address):
            with history_step("restore-and-write"):
                metrics = _instrument(device, COLD, key, size, phase2_baseline=phase2_baseline)
            with history_step("restart-and-retry"):
                device.run("shell", "am", "force-stop", TEST_PACKAGE)
                metrics.update(_instrument(device, RESTART, key, size, phase2_baseline=phase2_baseline))
        with history_step("sync-check"):
            metrics.update(_check_wire(exchanges, size))
        with history_step("database-check"):
            _check_database(path, owner, size)
    finally:
        device.clear_test_data()
    for name, exchange in zip(("cold", "unchanged", "oneReport"), exchanges[:3], strict=True):
        metrics[name + "ResponseBytes"] = exchange["responseBytes"]
        metrics[name + "RequestBytes"] = exchange["requestBytes"]
        metrics[name + "LoopbackServerMs"] = exchange["serverMs"]
    metrics["reportCount"] = size
    check_metrics(metrics, size, phase2_baseline=phase2_baseline)
    return metrics


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3, help="independent trials per history size (default 3)")
    parser.add_argument("--size", choices=SIZES, type=int, help="Measure one history size for diagnostics")
    parser.add_argument("--phase2-baseline", action="store_true",
                        help="measure an installed Phase 2 test APK with its original metric schema")
    parser.add_argument("--test-apk", type=Path, help="expected installed instrumentation APK (defaults to this build)")
    parser.add_argument("--report", type=Path, help="new JSON file to preserve completed trials even if a later trial fails")
    options = parser.parse_args(argv)
    if options.runs < 1:
        parser.error("--runs must be positive")
    artifact = (nullcontext(PHASE2_SHA256) if options.phase2_baseline and options.test_apk is None
                else stable_apk(options.test_apk or MOBILE / TEST_APK))
    with (history_batch(options, SIZES, TEST_PACKAGE, 1 if options.phase2_baseline else 2, summarize) as measure,
          artifact as digest):
        require_local_adb()
        device = Emulator()

        def run(size):
            with history_step("installed-before"):
                installed_bytes(device, TEST_PACKAGE, digest)
            with tempfile.TemporaryDirectory(prefix="edulens-android-history-") as temp:
                result = run_trial(device, Path(temp).resolve(), size, phase2_baseline=options.phase2_baseline)
            with history_step("installed-after"):
                installed_bytes(device, TEST_PACKAGE, digest)
            return result

        measure({"instrumentationSha256": digest}, lambda: measurement_environment(device), run)


if __name__ == "__main__":
    run_command(main)
