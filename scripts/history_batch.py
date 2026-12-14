"""Keep interrupted emulator trials separate from verified, complete history batches."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree.ElementTree import ParseError

import httpx

MEASUREMENT_ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError, sqlite3.Error,
                      ParseError, httpx.HTTPError, HTTPException, ArithmeticError, LookupError, TypeError)

# Only these markers may cross the instrumentation boundary. Never copy a stack,
# accessibility dump, command line or server response into a report.
UI_FAILURES = {
    "restore-control", "unexpected-existing-report", "report-unconfirmed", "browse-control", "touch-rejected",
    "history-not-opened", "history-load-failed", "history-no-rows", "history-wrong-newest", "history-swipe-stalled",
    "history-wrong-row", "swipe-rejected", "frame-counters",
}


class HistoryFailure(RuntimeError):
    def __init__(self, stage):
        super().__init__(f"History measurement stopped during {stage}.")
        self.stage = stage


@contextmanager
def history_step(stage):
    """Name a host operation without exposing its inputs in a failure."""
    try:
        yield
    except HistoryFailure:
        raise
    except MEASUREMENT_ERRORS:
        raise HistoryFailure(stage) from None


def _masked_observation(error, enclosing_error):
    # A finally block may replace the observer exception. A sanitized host
    # exception raised "from None" still retains that original __context__.
    seen = {id(error)}
    earlier = error.__context__
    while earlier is not None and earlier is not enclosing_error and id(earlier) not in seen:
        if isinstance(earlier, HistoryFailure) and type(earlier.stage) is str and earlier.stage in UI_FAILURES:
            return earlier.stage
        seen.add(id(earlier))
        earlier = earlier.__context__
    return None


def read_metrics(raw):
    """Device counters must be an unambiguous JSON object before they are recorded."""
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Repeated metric.")
        return result

    try:
        result = json.loads(raw, object_pairs_hook=unique)
        json.dumps(result, allow_nan=False)
        if not isinstance(result, dict):
            raise TypeError("Expected an object.")
    except (ValueError, TypeError, RecursionError):
        raise RuntimeError("Invalid history metrics.") from None
    return result


def _identity(path):
    current = path.lstat()
    return current.st_dev, current.st_ino, current.st_mtime_ns, current.st_size


def _publish(path, record, previous):
    """An interrupted write leaves the last complete checkpoint readable."""
    pending = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".edulens-", mode="w", encoding="utf-8", delete=False) as stream:
            pending = Path(stream.name)
            json.dump(record, stream, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        written = _identity(pending)
        if previous is None:
            os.link(pending, path)  # Exclusive creation, even if the destination is a symlink.
        elif _identity(path) != previous:
            raise FileExistsError("History report changed during measurement.")
        else:
            pending.replace(path)
        return written
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


@contextmanager
def history_batch(options, sizes, package, version, summarize):
    """Publish summaries only after all trials and the enclosing build checks pass."""
    requested = [options.size] if options.size else list(sizes)
    trials = {}
    record = {"format": 1, "package": package, "measurementVersion": version, "runsPerSize": options.runs,
              "requestedSizes": requested, "outcome": "incomplete", "stage": "setup", "partialTrials": trials}
    previous = None
    enclosing_error = sys.exception()

    def checkpoint():
        nonlocal previous
        if options.report:
            previous = _publish(options.report, record, previous)

    def measure(metadata, environment, run):
        initial = environment()
        record.update(initial, **metadata, stage="trial")
        for size in requested:
            group = trials[str(size)] = []
            for number in range(1, options.runs + 1):
                record.update(size=size, trial=number)
                checkpoint()
                print(f"Running {size} reports, trial {number}/{options.runs}", file=sys.stderr, flush=True)
                result = run(size)
                with history_step("environment"):
                    if environment() != initial:
                        raise RuntimeError("The checkout, dependencies or emulator settings changed during measurement.")
                group.append(result)
        del record["size"], record["trial"]
        record["stage"] = "final-check"
        checkpoint()

    checkpoint()
    try:
        yield measure
        if record["stage"] != "final-check":
            raise RuntimeError("No history measurements completed.")
        results = {size: summarize(group) for size, group in trials.items()}
    except (Exception, KeyboardInterrupt) as error:
        record["outcome"] = "failed"
        if isinstance(error, HistoryFailure):
            record["stage"] = error.stage
        if "trial" in record:
            observation = _masked_observation(error, enclosing_error)
            if observation is not None and observation != record["stage"]:
                record["observationFailure"] = observation
        if isinstance(error, KeyboardInterrupt):
            record["interrupted"] = True
        print(f"History measurement stopped during {record['stage']}.", file=sys.stderr)
        checkpoint()
        raise
    del record["partialTrials"]
    record.update(outcome="passed", stage="complete", sizes=results)
    checkpoint()
    if not options.report:
        print(json.dumps(record, indent=2, allow_nan=False))


def run_command(main):
    try:
        main()
    except FileExistsError:
        sys.exit("Choose a new history report path. Existing results are preserved.")
    except (*MEASUREMENT_ERRORS, KeyboardInterrupt):
        # An exception may contain keys, UI contents or a raw Android command.
        sys.exit("Could not complete the history measurement. Keep any partial report.")
