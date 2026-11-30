"""Benchmark 20 synthetic pages over an isolated, live product server."""
import argparse
import json
import math
import statistics
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

if __package__:
    from .local_server import ROOT, local_server
else:
    from local_server import ROOT, local_server


def health(address):
    with urlopen(f"http://{address}/health", timeout=5) as response:
        return json.load(response)


def ask(ws, turn, question):
    start = time.perf_counter()
    ws.send(json.dumps({"type": "ask", "id": turn, "text": question}))
    words = []
    while True:
        event = json.loads(ws.recv(timeout=50))
        if event.get("id") != turn:
            raise ValueError("Unexpected turn")
        if event["type"] == "say":
            words.append(event["text"])
        if event["type"] in ("done", "notice", "error"):
            return words, event["type"] == "done", (time.perf_counter() - start) * 1000


def usage_delta(before, after):
    if after["providerCalls"] - before["providerCalls"] != 1 or after["unpricedCalls"] != before["unpricedCalls"]:
        return None
    return after["estimatedUsd"] - before["estimatedUsd"]


def evaluate(address, directory, cases):
    start = health(address)
    if not start["glasses_key_configured"]:
        return {"status": "OPENAI_API_KEY required", "pagesRun": 0, "model": start["glasses_model"]}
    correct = failures = 0
    latencies, read_costs, guided_costs = [], [], []
    for case in cases:
        frame = (directory / case["file"]).read_bytes()
        try:
            with connect(f"ws://{address}/api/v1/glasses/live", open_timeout=8) as ws:
                ws.send(json.dumps({"type": "start", "lesson": "math", "source": "phone_stand"}))
                if json.loads(ws.recv(timeout=5))["type"] != "ready":
                    raise ValueError("Server unavailable")
                before = health(address)["telemetry"]
                ws.send(frame)
                words, done, latency = ask(ws, 1, case["query"])
                after = health(address)["telemetry"]
                if not done or after["providerCalls"] != before["providerCalls"] + 1:
                    failures += 1
                    continue
                latencies.append(latency)
                read_costs.append(usage_delta(before, after))
                if words != [f"I read {case['expected']}. Is that right?"]:
                    continue
                correct += 1
                ask(ws, 2, "yes")
                ws.send(frame)
                _, guided_done, _ = ask(ws, 3, "Which step should I try first and why?")
                guided_costs.append(usage_delta(after, health(address)["telemetry"]) if guided_done else None)
        except (OSError, TimeoutError, ValueError, WebSocketException):
            failures += 1
    # Predeclared 15-minute workload: three page reads plus twelve guided follow-ups.
    # Local practice and playback consume no model tokens.
    cost = None
    if len(read_costs) == len(cases) and len(guided_costs) == correct and guided_costs and None not in read_costs + guided_costs:
        cost = 3 * statistics.mean(read_costs) + 12 * statistics.mean(guided_costs)
    median_ms = statistics.median(latencies) if latencies else None
    p95 = sorted(latencies)[math.ceil(0.95 * len(latencies)) - 1] if latencies else None
    passed = correct >= 18 and failures == 0 and median_ms is not None and median_ms < 2500 and cost is not None and cost <= .35
    return {"status": "pass" if passed else "target missed or incomplete", "model": start["glasses_model"],
            "pagesRun": len(cases), "correctReadbacks": correct, "errors": failures,
            "timedReads": len(latencies), "medianReadMs": median_ms, "p95ReadMs": p95,
            "pricedGuidedTurns": sum(c is not None for c in guided_costs), "estimatedUsdPer15Minutes": cost,
            "pageReadsPerLesson": 3, "guidedTurnsPerLesson": 12}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=Path, default=ROOT / "data/eval/pages")
    options = parser.parse_args()
    cases = json.loads((options.pages / "manifest.json").read_text())
    if len(cases) != 20 or len({c["file"] for c in cases}) != 20:
        parser.error("Provide 20 distinct worksheet images with reference expressions")
    with local_server() as address:
        result = evaluate(address, options.pages, cases)
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "pass" else 2 if result["pagesRun"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
