"""Measure learner record sync over loopback using only disposable synthetic histories."""

import argparse
import hashlib
import json
import re
import secrets
import sqlite3
import statistics
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Barrier
from uuid import UUID

import httpx

if __package__:
    from .local_server import local_server
else:
    from local_server import local_server

ENDPOINT = "/api/v1/learning-record/sync"
SIZES = (100, 1_000, 2_500)


def report(index):
    item, topic = ((0, "equivalent_fractions"), (5, "ratios"), (8, "equations"), (11, "equations"),
                   (13, "algebraic_fractions"))[index % 5]
    valid = index % 4 != 0
    check = {"item": item, "result": "matched" if valid else "revisit",
             "reasoningStatus": "valid" if valid else "guessed_or_unclear"}
    phone = index % 2 == 0
    return {
        "lessonId": str(UUID(int=index + 1, version=4)), "started": 1_700_000_000_000 + (index // 2) * 120_000,
        "source": "phone_stand" if phone else "glasses", "seconds": 42, "questions": 4, "answers": 3,
        "displayed": 3 if phone else 0, "heard": 2 if phone else 3, "cues": 0 if phone else 1,
        "practice": topic, "guided": True, "check": check, "attempts": [check],
    }


def create_record_app():
    # Uvicorn imports this factory in the child process, without importing the model or dotenv.
    from fastapi import FastAPI

    from src.api.learning_records import router

    app = FastAPI()
    app.include_router(router)

    @app.middleware("http")
    async def include_sqlite_timings(request, call_next):
        response = await call_next(request)
        timing = getattr(request.state, "record_write_times", None)
        if timing is not None:
            reserve_start, reserve_end, commit_ms = timing
            begin_ms = (reserve_end - reserve_start) / 1e6
            response.headers["Server-Timing"] = f"sqlite-reserve;dur={begin_ms:.3f}, sqlite-commit;dur={commit_ms:.3f}"
            response.headers["X-Benchmark-Reservation-Ns"] = f"{reserve_start},{reserve_end}"
        return response

    return app


def learner_client(host, key, record_format=4):
    return httpx.Client(base_url=f"http://{host}", timeout=20, trust_env=False, params={"format": record_format},
                        headers={"Authorization": f"Bearer {key}", "Accept-Encoding": "identity"})


@contextmanager
def record_service(db, key, record_format):
    # The child owns its environment. No configured database, learner key, model or dotenv is used.
    digest = hashlib.sha256(key.encode()).hexdigest()
    with (
        local_server(application="scripts.measure_history:create_record_app", ready_path="/openapi.json",
                     EDULENS_RECORD_DB=str(db), EDULENS_RECORD_KEY_HASHES=digest,
                     OPENAI_API_KEY="", EDULENS_REALTIME_MODEL="", PYTHON_DOTENV_DISABLED="1") as host,
        learner_client(host, key, record_format) as client,
    ):
        yield client


def params(state):
    return {} if state is None else {"since": state["cursor"], "syncToken": state["syncToken"]}


def sync(client, state=None, *, reservation_window=False, **changes):
    start = time.perf_counter_ns()
    response = client.post(ENDPOINT, params=params(state), json=changes)
    received = time.perf_counter_ns()
    response.raise_for_status()
    payload = response.json()
    decoded = time.perf_counter_ns()
    require(payload["format"] == int(response.request.url.params["format"]), "Unexpected record format")
    metrics = {"bodyBytes": len(response.content), "receiveMs": (received - start) / 1e6,
               "decodeReadyMs": (decoded - start) / 1e6}
    for operation, duration in re.findall(r"sqlite-(reserve|commit);dur=(\d+\.\d+)", response.headers.get("Server-Timing", "")):
        metrics[operation + "Ms"] = float(duration)
    if reservation_window:
        bounds = re.fullmatch(r"(\d+),(\d+)", response.headers.get("X-Benchmark-Reservation-Ns", ""))
        require(bounds is not None, "Missing SQLite reservation interval for the competing write")
        metrics["reserveStartNs"], metrics["reserveEndNs"] = map(int, bounds.groups())
    return payload, metrics


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify(payload, entries, *, full, flagged=()):
    expected = sorted(entries, key=lambda entry: (-entry["started"], entry["lessonId"]))
    require(payload["fullSnapshot"] is full, "Unexpected snapshot type")
    require(payload["entries"] == expected, "Report content, IDs or ordering differed")
    require(sorted(payload["flagged"]) == sorted(flagged), "Flagged identities differed")
    require(not payload["removed"] and not payload["reviewDeleted"], "Unexpected tombstone")
    if payload["format"] == 4:
        require(payload["legacyDeleteTokens"] == {} and payload["unconfirmedRemovals"] == [],
                "Unexpected legacy-deletion evidence for UUID-only history")
    require(payload["profile"] is None and not payload["profileAccepted"], "Unexpected learner preferences")


def verify_retry(client, db, state, entries, flag, check_lock):
    pending = report(len(entries))
    changes = {"entries": [pending]}
    lock_ms = None
    if check_lock:
        # Block a real write past SQLite's configured busy timeout; retain the same pending entry for retry.
        with closing(sqlite3.connect(db)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            start = time.perf_counter_ns()
            failed = client.post(ENDPOINT, params=params(state), json=changes)
            lock_ms = (time.perf_counter_ns() - start) / 1e6
            require(failed.status_code == 503, "A locked write did not report unavailability")
        untouched, _ = sync(client, state)
        verify(untouched, [], full=False)
        require(untouched["cursor"] == state["cursor"], "Failed write advanced the cursor")

    # A restoring client has an offline edit but no usable cursor. Drop the first full
    # response after reading a prefix, before decoding it or acknowledging the pending edit.
    with client.stream("POST", ENDPOINT, params=params(None), json=changes) as response:
        response.raise_for_status()
        partial = next(response.iter_bytes(chunk_size=128))
        require(len(partial) == 128 and int(response.headers["content-length"]) > len(partial),
                "Restore fixture did not leave a partial response")
    recovered, _ = sync(client, entries=[pending])
    verify(recovered, [*entries, pending], full=True, flagged=[flag])
    require(recovered["cursor"] == state["cursor"] + 1, "Lost reply or retry changed the cursor twice")
    again, _ = sync(client, recovered)
    verify(again, [], full=False)
    require(again["syncToken"] == recovered["syncToken"], "Unchanged sync lost the recovered cursor")
    return lock_ms


def summary(values):
    return {name: round(value, 3) for name, value in (
        ("median", statistics.median(values)), ("min", min(values)), ("max", max(values))
    )}


def contended_restore(client, db, state, entries, flag):
    """A restore must finish on the old snapshot while a second client submits a flag."""
    restored_entry = report(len(entries))  # The pending upload from verify_retry.
    before, _ = sync(client, state)
    verify(before, [restored_entry], full=False)
    require(before["cursor"] == state["cursor"] + 1, "The pending save advanced the cursor unexpectedly")
    new_flag = restored_entry["lessonId"]
    ready = Barrier(2, timeout=10)

    def flag_report():
        ready.wait()
        return sync(client, before, reservation_window=True, flagged=[new_flag])

    # Hold a writer reservation until the full HTTP response is in memory. SQLite still
    # admits readers. The second request can only acquire its reservation after release.
    with ThreadPoolExecutor(max_workers=1) as pool:
        with closing(sqlite3.connect(db)) as holder:
            holder.execute("BEGIN IMMEDIATE")
            waiting = pool.submit(flag_report)
            ready.wait()
            restored, read_metrics = sync(client)
            releasing = time.monotonic_ns()
        changed, write_metrics = waiting.result()

    # Both processes use the same host monotonic clock. A write that reached SQLite
    # only after release can pass every data check below without ever waiting.
    started = write_metrics.pop("reserveStartNs")
    acquired = write_metrics.pop("reserveEndNs")
    require(started < releasing <= acquired, "SQLite reservation did not overlap the held writer lock")
    write_metrics["overlapMs"] = (releasing - started) / 1e6
    verify(restored, [*entries, restored_entry], full=True, flagged=[flag])
    require(params(restored) == params(before), "Concurrent restore mixed snapshots")
    verify(changed, [restored_entry], full=False, flagged=[new_flag])
    require(changed["cursor"] == before["cursor"] + 1, "Concurrent flag advanced the cursor unexpectedly")
    require({"reserveMs", "commitMs"} <= write_metrics.keys(), "SQLite write timings are missing")
    caught_up, _ = sync(client, restored)
    require(caught_up == changed, "A restoring phone could not recover the exact concurrent edit")
    return read_metrics, write_metrics


def measure(count, repeats, record_format=4):
    if count < 1 or repeats < 1:
        raise ValueError("History size and repeat count must be positive.")
    if record_format not in {3, 4}:
        raise ValueError("This rehearsal requires record format 3 or 4.")
    entries = [report(index) for index in range(count)]
    key = secrets.token_urlsafe(32)
    samples = {"coldRestore": [], "unchanged": [], "singleFlag": [], "concurrentRestore": [], "waitingFlag": []}
    with tempfile.TemporaryDirectory(prefix="edulens-history-") as work:
        seed = Path(work, "seed.sqlite3")
        with record_service(seed, key, record_format) as client:
            state = None
            for offset in range(0, count, 100):
                state, _ = sync(client, state, entries=entries[offset:offset + 100])

        for trial in range(repeats):
            db = Path(work, f"trial-{trial}.sqlite3")
            # All seed connections are closed. SQLite's backup copies the complete committed database.
            with closing(sqlite3.connect(seed)) as source, closing(sqlite3.connect(db)) as destination:
                source.backup(destination)
            with record_service(db, key, record_format) as client:
                restored, sample = sync(client)
                verify(restored, entries, full=True)
                samples["coldRestore"].append(sample)
                unchanged, sample = sync(client, restored)
                verify(unchanged, [], full=False)
                require(unchanged["cursor"] == restored["cursor"] and unchanged["syncToken"] == restored["syncToken"],
                        "Read advanced the cursor")
                samples["unchanged"].append(sample)
                flagged = entries[count // 2]
                changed, sample = sync(client, unchanged, flagged=[flagged["lessonId"]])
                verify(changed, [flagged], full=False, flagged=[flagged["lessonId"]])
                require(changed["cursor"] == unchanged["cursor"] + 1, "Flag did not create exactly one change")
                samples["singleFlag"].append(sample)
                wait = verify_retry(client, db, changed, entries, flagged["lessonId"], check_lock=trial == 0)
                if wait is not None:
                    locked_write_ms = wait
                restore_sample, flag_sample = contended_restore(client, db, changed, entries, flagged["lessonId"])
                samples["concurrentRestore"].append(restore_sample)
                samples["waitingFlag"].append(flag_sample)
            with closing(sqlite3.connect(db)) as conn:
                require(conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "SQLite integrity check failed")

    totals = {operation: {metric: summary([sample[metric] for sample in observations]) for metric in observations[0]}
              for operation, observations in samples.items()}
    return {"format": record_format, "reports": count, "repeats": repeats, "operations": totals,
            "lockedWrite503Ms": round(locked_write_ms, 3), "verifiedRetryAndIntegrityTrials": repeats,
            "verifiedConcurrentTrials": repeats}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=5, help="fresh server processes per history size (default 5)")
    parser.add_argument("--format", type=int, choices=(3, 4), default=4, help="record sync protocol (default 4)")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    print(json.dumps([measure(size, args.repeats, args.format) for size in SIZES], indent=2))


if __name__ == "__main__":
    main()
