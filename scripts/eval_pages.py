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

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

if __package__:
    from .eval_evidence import (
        budget_stop,
        call_receipt,
        complete_reply_usage,
        cumulative_usage,
        fixture_path,
        operation_outcomes,
        positive_budget,
        read_manifest,
        reconciled_usage,
        run_conditions,
        spend,
        successful_operations,
        sum_token_counts,
        validate_pages,
    )
    from .local_server import ROOT, local_server, loopback
else:
    from eval_evidence import (
        budget_stop,
        call_receipt,
        complete_reply_usage,
        cumulative_usage,
        fixture_path,
        operation_outcomes,
        positive_budget,
        read_manifest,
        reconciled_usage,
        run_conditions,
        spend,
        successful_operations,
        sum_token_counts,
        validate_pages,
    )
    from local_server import ROOT, local_server, loopback


def health(address):
    with loopback.open(f"http://{address}/health", timeout=5) as response:
        state = json.load(response)
    if not isinstance(state, dict) or "telemetry" not in state:
        raise ValueError("Invalid health response.")
    return state


def ask(ws, turn, question):
    start = time.perf_counter()
    ws.send(json.dumps({"type": "ask", "id": turn, "text": question}))
    words = []
    while True:
        event = json.loads(ws.recv(timeout=50))
        if not isinstance(event, dict) or type(event.get("id")) is not int or event["id"] != turn:
            raise ValueError("Unexpected turn")
        if event["type"] == "say":
            if not isinstance(event.get("text"), str) or not event["text"].strip():
                raise ValueError("Empty or invalid speech")
            words.append(event["text"])
        if event["type"] in ("done", "notice", "error"):
            return words, event["type"] == "done", (time.perf_counter() - start) * 1000


GUIDED_QUESTION = ("Which operation should I try first? For a fraction or ratio, scale the left pair "
                   "to the right pair. For an equation, undo any addition or subtraction first on both sides. "
                   "Say just the operation and the number.")
NUMBER_NAMES = {word: str(i) for i, word in enumerate(["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"])}
DENOMINATORS = {"half": 2, "third": 3, "quarter": 4, "fourth": 4, "fifth": 5}


def page_prompts(cases):
    """The fixed plan. Only an exact readback gets confirmation and guidance."""
    return [[case["query"], "yes", GUIDED_QUESTION] for case in cases]


def matches_first_step(speech, case):
    """Score the whole spoken instruction against an independently specified operation."""
    if not isinstance(speech, list) or not speech or not all(isinstance(line, str) and line.strip() for line in speech):
        return False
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


class StopMeasurement(ValueError):
    """A budget or evidence check stopped the short benchmark."""


def p95(samples):
    return sorted(samples)[math.ceil(.95 * len(samples)) - 1] if samples else None


def projected_cost(reads, guides):
    # Decimal prices can land exactly at the inclusive threshold of 35 cents.
    def mean(prices):
        return sum(Fraction(str(price)) for price in prices) / len(prices)

    return float(3 * mean(reads) + 12 * mean(guides))


def evaluate(address, directory, cases, budget_usd=None, *, on_usage=None):
    if budget_usd is not None:
        budget_usd = positive_budget(budget_usd)
    start = health(address)
    environment = start.get("evaluationMode", "live")
    if environment not in ("live", "simulated"):
        raise ValueError("Unexpected evaluation environment.")
    if environment == "live" and not start["glasses_key_configured"]:
        return {"status": "OPENAI_API_KEY required", "pagesRun": 0, "model": start["glasses_model"]}
    validate_pages(cases)
    conditions = run_conditions(directory, cases, start["glasses_model"], "20-independent-pages", page_prompts(cases))
    conditions["environment"] = environment
    initial = start["telemetry"]
    if not cumulative_usage(initial, initial):
        raise ValueError("Starting usage is unavailable.")
    latest = initial
    observations = []
    submitted = 0
    billing_gap = False
    correct = attempted = 0
    guided_matched = 0
    missed_steps, missed_reads, failures = [], [], []
    stopped = None
    latencies, guided_latencies, read_costs, guided_costs = [], [], [], []
    model = start["glasses_model"]

    def snapshot(*, idle=False):
        nonlocal latest, billing_gap
        state = health(address)
        if not cumulative_usage(latest, state.get("telemetry")):
            billing_gap = True
            raise StopMeasurement("Cumulative usage became unavailable or decreased.")
        previous, latest = latest, state["telemetry"]
        if on_usage:
            on_usage(spend(initial, latest))
        if state.get("glasses_model") != model or state.get("evaluationMode", "live") != environment:
            billing_gap = True
            raise StopMeasurement("The model or evaluation environment changed during measurement.")
        if idle and any(previous.get(key) != latest.get(key)
                        for key in ("providerCalls", "unpricedCalls", "pricedTokens", "pricedTokenCounts", "estimatedUsd")):
            billing_gap = True
            if budget_usd is not None:
                raise StopMeasurement("The server recorded usage between provider requests.")
        return latest

    def measured_turn(ws, row, kind, turn, question, frame):
        nonlocal submitted, billing_gap
        before = snapshot(idle=True)
        reason = budget_stop(initial, before, budget_usd, submitted)
        if reason:
            raise StopMeasurement(reason)
        ws.send(frame)
        submitted += 1
        row.update({kind + "Completed": False, kind + "Receipt": None, kind + "Usd": None})
        try:
            words, done, latency = ask(ws, turn, question)
            row["readback" if kind == "read" else "firstStep"] = words
            row.update({kind + "Completed": done, kind + "Ms": latency})
        finally:
            # A dropped reply can still cost money. Attribute its receipt before moving on.
            try:
                after = snapshot()
            except (OSError, ValueError):
                billing_gap = True
                if budget_usd is not None:
                    raise StopMeasurement("Usage for a submitted call could not be observed.") from None
                raise
            receipt = call_receipt(before, after, model)
            row[kind + "Receipt"] = receipt
            row[kind + "Usd"] = receipt["pricedPortionUsd"] if receipt else None
            if receipt is None or (row[kind + "Completed"] and not complete_reply_usage(receipt)):
                billing_gap = True
                if budget_usd is not None:
                    raise StopMeasurement(f"Expected one fully priced call for {kind}.")
        return words, done, latency

    for case in cases:
        try:
            if stopped := budget_stop(initial, latest, budget_usd, submitted):
                break
            attempted += 1
            row = {"file": case["file"]}
            observations.append(row)
            frame = fixture_path(directory, case["file"]).read_bytes()
            with connect(f"ws://{address}/api/v1/glasses/live", open_timeout=8, proxy=None) as ws:
                ws.send(json.dumps({"type": "start", "lesson": "math", "source": "phone_stand"}))
                if json.loads(ws.recv(timeout=5))["type"] != "ready":
                    raise ValueError("Server unavailable")
                words, done, latency = measured_turn(ws, row, "read", 1, case["query"], frame)
                if not done or not words:
                    failures.append({"file": case["file"], "message": "Page read did not complete with one provider call."})
                    continue
                latencies.append(latency)
                read_costs.append(row["readUsd"])
                if words != [f"I read {case['expected']}. Is that right?"]:
                    missed_reads.append({"file": case["file"], "expected": case["expected"], "speech": words})
                    continue
                correct += 1
                if stopped := budget_stop(initial, latest, budget_usd, submitted):
                    break
                _, confirmed, _ = ask(ws, 2, "yes")
                if not confirmed:
                    failures.append({"file": case["file"], "message": "Page confirmation did not complete."})
                    continue
                hint, guided_done, guided_ms = measured_turn(ws, row, "guided", 3, GUIDED_QUESTION, frame)
                if guided_done:
                    guided_latencies.append(guided_ms)
                if guided_done and matches_first_step(hint, case):
                    guided_matched += 1
                else:
                    missed_steps.append({"file": case["file"], "expected": case["firstStep"], "speech": hint})
                if not guided_done:
                    failures.append({"file": case["file"], "message": "Guided reply did not complete."})
                guided_costs.append(row["guidedUsd"] if guided_done else None)
        except StopMeasurement as error:
            stopped = str(error)
            break
        except (OSError, KeyError, TypeError, ValueError, WebSocketException):
            failures.append({"file": case["file"], "message": "The lesson connection or measurement data was interrupted."})
    usage_complete = False
    outcomes = None
    try:
        snapshot(idle=True)
        usage_complete = True
        outcomes = operation_outcomes(initial, latest)
    except (OSError, KeyError, TypeError, ValueError):
        failures.append({"message": "Final usage unavailable."})
    actual = spend(initial, latest)
    measured_receipts = [row[key] for row in observations for key in ("readReceipt", "guidedReceipt") if row.get(key)]
    first_tokens, last_tokens = initial.get("pricedTokens"), latest.get("pricedTokens")
    priced_tokens = None
    if type(first_tokens) is int and type(last_tokens) is int and 0 <= first_tokens <= last_tokens:
        priced_tokens = last_tokens - first_tokens
    usage_complete = usage_complete and not billing_gap and reconciled_usage(initial, latest, measured_receipts, submitted)
    if budget_usd is not None and actual["pricedPortionUsd"] is not None and actual["pricedPortionUsd"] > budget_usd:
        stopped = stopped or "Observed spend exceeded the run budget on the final submitted call."
    # Predeclared 15-minute workload: three page reads plus twelve guided follow-ups.
    # Local practice and playback consume no model tokens.
    cost = None
    if len(read_costs) == len(cases) and len(guided_costs) == correct and guided_costs and None not in read_costs + guided_costs:
        cost = projected_cost(read_costs, guided_costs)
    median_ms = statistics.median(latencies) if latencies else None
    passed = (attempted == len(cases) == 20 and not stopped and correct >= 18 and guided_matched == correct
              and not failures and usage_complete
              and successful_operations(outcomes, pages=len(cases), guided=correct)
              and median_ms is not None and median_ms < 2500 and cost is not None and cost <= .35)
    return {"status": "pass" if passed else "target missed or incomplete", "model": start["glasses_model"],
            "pagesRun": attempted, "correctReadbacks": correct, "errors": len(failures), "pageErrors": failures,
            "missedReadbacks": missed_reads, "conditions": conditions, **actual,
            "observations": observations, "usageComplete": usage_complete, "outcomes": outcomes,
            "runBudgetUsd": budget_usd, "stopped": stopped,
            "matchedFirstSteps": guided_matched, "missedFirstSteps": missed_steps,
            "timedReads": len(latencies), "medianReadMs": median_ms, "p95ReadMs": p95(latencies),
            "pricedTokens": priced_tokens, "pricedTokenCounts": sum_token_counts(measured_receipts) if usage_complete else None,
            "medianGuidedMs": statistics.median(guided_latencies) if guided_latencies else None,
            "p95GuidedMs": p95(guided_latencies),
            "pricedGuidedTurns": sum(c is not None for c in guided_costs), "estimatedUsdPer15Minutes": cost,
            "pageReadsPerLesson": 3, "guidedTurnsPerLesson": 12}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=Path, default=ROOT / "data/eval/pages")
    parser.add_argument("--budget-usd", type=positive_budget, required=True,
                        help="Stop before the next provider call when reported spend reaches this limit. A submitted call can exceed it.")
    options = parser.parse_args()
    try:
        cases = read_manifest(options.pages)
        with local_server() as address:
            result = evaluate(address, options.pages, cases, options.budget_usd)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        result = {"status": "incomplete", "pagesRun": 0, "pageErrors": [{"message": str(error)}],
                  "pricedPortionUsd": None}
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "pass" else 2 if result["status"] == "OPENAI_API_KEY required" else 1


if __name__ == "__main__":
    sys.exit(main())
