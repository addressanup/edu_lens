"""Benchmark 20 synthetic pages over an isolated, live product server."""
import argparse
import json
import math
import re
import statistics
import sys
import time
from fractions import Fraction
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


GUIDED_QUESTION = ("Which operation should I try first? For a fraction or ratio, scale the left pair "
                   "to the right pair. For an equation, undo any addition or subtraction first on both sides. "
                   "Say just the operation and the number.")
NUMBER_NAMES = {word: str(i) for i, word in enumerate("zero one two three four five six seven eight nine ten".split())}
DENOMINATORS = {"half": 2, "third": 3, "quarter": 4, "fourth": 4, "fifth": 5}


def matches_first_step(speech, case):
    """Score the whole spoken instruction against an independently specified operation."""
    words = " ".join(" ".join(speech).lower().split()).rstrip(".!")
    words = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", words)
    words = re.sub(r"\b(?:" + "|".join(NUMBER_NAMES) + r")\b", lambda m: NUMBER_NAMES[m[0]], words)
    words = re.sub(r"\b(?:a|1) (half|third|quarter|fourth|fifth)\b",
                   lambda m: f"1/{DENOMINATORS[m[1]]}", words)
    words = re.sub(r"\b(?:negative|minus) (?=\d)", "-", words)
    scale = "/" in case["expected"] or ":" in case["expected"]
    target = r"(?:both (?:numbers|terms|quantities)|(?:the )?numerator and (?:the )?denominator)" if scale else "both sides"
    amount = r"(-?(?:\d+/[1-9]\d*|\d*\.\d+|\d+))"
    patterns = {
        "multiply": rf"multiply(?: {target} by| by)? {amount}",
        "divide": rf"divide(?: {target} by| by)? {amount}",
        "add": rf"add {amount}(?: to {target})?",
        "subtract": rf"subtract {amount}(?: from {target})?",
    }
    operation, operand = case["firstStep"].split()
    short = re.fullmatch(rf"(double|triple|halve)(?: {target})?", words)
    if short:
        words = {"double": "multiply by 2", "triple": "multiply by 3", "halve": "divide by 2"}[short[1]]
    for action, pattern in patterns.items():
        match = re.fullmatch(pattern, words)
        if match:
            value = Fraction(match[1])
            if action == operation:
                return value == Fraction(operand)
            if {action, operation} == {"multiply", "divide"}:
                return value * Fraction(operand) == 1
            return {action, operation} == {"add", "subtract"} and value == -Fraction(operand)
    return False


def evaluate(address, directory, cases):
    start = health(address)
    if not start["glasses_key_configured"]:
        return {"status": "OPENAI_API_KEY required", "pagesRun": 0, "model": start["glasses_model"]}
    correct = failures = 0
    guided_matched = 0
    missed_steps = []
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
                _, confirmed, _ = ask(ws, 2, "yes")
                if not confirmed:
                    failures += 1
                    continue
                ws.send(frame)
                hint, guided_done, _ = ask(ws, 3, GUIDED_QUESTION)
                if guided_done and matches_first_step(hint, case):
                    guided_matched += 1
                else:
                    missed_steps.append({"file": case["file"], "expected": case["firstStep"], "speech": hint})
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
    passed = (correct >= 18 and guided_matched == correct and failures == 0
              and median_ms is not None and median_ms < 2500 and cost is not None and cost <= .35)
    return {"status": "pass" if passed else "target missed or incomplete", "model": start["glasses_model"],
            "pagesRun": len(cases), "correctReadbacks": correct, "errors": failures,
            "matchedFirstSteps": guided_matched, "missedFirstSteps": missed_steps,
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
    if any(not re.fullmatch(r"(?:multiply|divide|add|subtract) [1-9]\d*", c.get("firstStep", "")) for c in cases):
        parser.error("Each fixture needs a firstStep such as 'divide 3' or 'subtract 5'.")
    with local_server() as address:
        result = evaluate(address, options.pages, cases)
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "pass" else 2 if result["pagesRun"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
