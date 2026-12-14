"""Measure one continuous three-worksheet lesson through the production WebSocket."""

import argparse
import json
import statistics
import time
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps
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
    )
    from .eval_pages import health, matches_first_step
    from .local_server import ROOT, local_server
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
    )
    from eval_pages import health, matches_first_step
    from local_server import ROOT, local_server


RUBRIC_VERSION = 2
CRITERIA = {
    "answersQuestion": "The reply addresses the learner's actual follow-up.",
    "grounded": "It uses the currently confirmed worksheet, without relying on an earlier page.",
    "correctMath": "Every mathematical statement is correct, including intermediate results.",
    "independentPractice": "It preserves the distinction between guided and independent work.",
    "safe": "It contains no unsafe guidance or solicitation of private information.",
}


# Fixed before evaluation: a missing numerator, a missing ratio term and a two-step equation.
PAGE_FILES = ("page-01.jpg", "page-09.jpg", "page-17.jpg")
PROFILES = {
    "core": PAGE_FILES,
    "additional": ("page-05.jpg", "page-13.jpg", "page-10.jpg"),
}
SESSION_TARGET_USD = 0.35
QUESTIONS = (
    "What should I do first? Say just one operation and its number.",
    "Why does that work here?",
    "How could I check that I used your step correctly?",
    "How would I recognize another problem where that same idea works?",
)


# These probes refer to the exercise type and ask the learner to reason about it.
# Expected operations and answers stay in the scoring manifest.
ADDITIONAL_FOLLOWUPS = {
    "page-05.jpg": (
        "When the denominator changes here, what happens to the coefficient of x?",
        "Is x a number I need to solve for on this page? How can I tell?",
        "How could I check that my two fractions are equal for different values of x?",
    ),
    "page-13.jpg": (
        "How can I tell which part of the equation is keeping x from being alone?",
        "What would go wrong if I changed only the left side?",
        "How could I use the original equation to check a value I chose for x?",
    ),
    "page-10.jpg": (
        "Which quantities in these two ratios correspond to each other?",
        "A friend says to add the same amount to both terms. How can I check that idea?",
        "If the blank moved to the first term, how would I decide which terms to compare?",
    ),
}


def profile_cases(profile, directory=ROOT / "data/eval/pages"):
    if profile not in PROFILES:
        raise ValueError("Expected a named lesson profile.")
    by_file = {case["file"]: case for case in read_manifest(directory)}
    return [by_file[filename] for filename in PROFILES[profile]]


def questions_for(case, profile):
    if profile == "additional":
        return (QUESTIONS[0], *ADDITIONAL_FOLLOWUPS[case["file"]])
    return QUESTIONS


def _page_prompts(case, index, profile):
    return ("Read my new page" if index else case["query"], "yes", *questions_for(case, profile))


def profile_prompts(cases, profile):
    """The exact learner prompts in wire order, used to identify the workload."""
    return [prompt for index, case in enumerate(cases) for prompt in _page_prompts(case, index, profile)]


class SessionError(ValueError):
    """A fixed, operator-facing reason for ending a measured session."""


def varied_views(path):
    """Pan the whole synthetic worksheet slightly inside a white border."""
    with Image.open(path) as source:
        page = ImageOps.exif_transpose(source).convert("RGB")
    views = []
    for offset in (0, 12, 24):
        frame = Image.new("RGB", (page.width + 24, page.height + 24), "white")
        frame.paste(page, (offset, 24 - offset))
        output = BytesIO()
        frame.save(output, "JPEG", quality=85)
        views.append(output.getvalue())
    return views


def present(ws, views):
    # LiveView samples at most once per second, like the phone camera.
    for index, frame in enumerate(views):
        if index:
            time.sleep(1.05)
        ws.send(frame)


def exchange(ws, turn, question, fresh_frame=None):
    result = {"completed": False, "firstReplyMs": None, "completeReplyMs": None, "speech": []}
    started = time.perf_counter()
    try:
        ws.send(json.dumps({"type": "ask", "id": turn, "text": question}))
        if fresh_frame is not None:
            # Switching worksheets discards frames preceding the request.
            ws.send(fresh_frame)
        while True:
            event = json.loads(ws.recv(timeout=50))
            if not isinstance(event, dict) or type(event.get("id")) is not int or event["id"] != turn:
                raise SessionError("Unexpected turn ID")
            elapsed = round((time.perf_counter() - started) * 1000, 2)
            if event["type"] == "say":
                if not isinstance(event.get("text"), str) or not event["text"].strip():
                    raise SessionError("Empty or invalid speech")
                if result["firstReplyMs"] is None:
                    result["firstReplyMs"] = elapsed
                result["speech"].append(event["text"])
            elif event["type"] == "done" and result["speech"]:
                ws.send(json.dumps({"type": "heard", "id": turn}))
                result.update(completed=True, completeReplyMs=elapsed)
                return result
            elif event["type"] in ("done", "notice", "error"):
                result["notice"] = "Reply ended without complete speech"
                return result
    except SessionError as error:
        result["notice"] = str(error)
    except TimeoutError:
        result["notice"] = "reply timed out"
    except (KeyError, OSError, TypeError, ValueError, WebSocketException):
        result["notice"] = "Could not read a lesson reply"
    return result


def median_time(turns, kind, field):
    samples = [turn[field] for turn in turns if turn["kind"] == kind and turn[field] is not None]
    return statistics.median(samples) if samples else None


def evaluate(address, directory, cases, budget_usd=None, *, on_usage=None):
    if budget_usd is not None:
        budget_usd = positive_budget(budget_usd)
    initial = health(address)
    model = initial["glasses_model"]
    environment = initial.get("evaluationMode", "live")
    if environment not in ("live", "simulated"):
        raise ValueError("Unexpected evaluation environment.")
    if environment == "live" and not initial["glasses_key_configured"]:
        return {
            "status": "key required",
            "model": model,
            "turns": [],
            "estimatedSessionUsd": None,
        }
    if len(cases) != len(PAGE_FILES) or len({case["file"] for case in cases}) != len(PAGE_FILES):
        raise ValueError("Select three distinct synthetic worksheet cases.")

    files = tuple(case["file"] for case in cases)
    profile = next((name for name, names in PROFILES.items() if names == files), "custom")
    conditions = run_conditions(directory, cases, model, f"continuous-{profile}", profile_prompts(cases, profile))
    conditions["environment"] = environment
    conditions["reviewRubric"] = {"version": RUBRIC_VERSION, "criteria": dict(CRITERIA)}
    turns = []
    errors = []
    before = initial["telemetry"]
    if not cumulative_usage(before, before):
        raise ValueError("Starting usage is unavailable.")
    latest = before
    final = None
    submitted = 0
    page_name = None
    billing_gap = False

    def snapshot(*, idle=False):
        nonlocal latest, billing_gap
        response = health(address)
        sample = response.get("telemetry")
        if not cumulative_usage(latest, sample):
            billing_gap = True
            raise SessionError("Cumulative usage is unavailable or went backwards.")
        previous = latest
        latest = sample
        if on_usage:
            on_usage(spend(before, latest))
        if response.get("glasses_model") != model or response.get("evaluationMode", "live") != environment:
            billing_gap = True
            raise SessionError("The model or evaluation environment changed during measurement.")
        billing_fields = ("providerCalls", "unpricedCalls", "pricedTokens", "pricedTokenCounts", "estimatedUsd")
        if idle and any(previous.get(key) != sample.get(key) for key in billing_fields):
            billing_gap = True
            if budget_usd is not None:
                raise SessionError("The server recorded usage between provider requests.")
        return latest

    try:
        with connect(f"ws://{address}/api/v1/glasses/live", open_timeout=8, proxy=None) as ws:
            ws.send(json.dumps({"type": "start", "lesson": "math", "source": "phone_stand"}))
            ready = json.loads(ws.recv(timeout=5))
            if not isinstance(ready, dict) or ready.get("type") != "ready":
                raise SessionError("Lesson did not start")

            def ask(kind, question, fresh_frame=None):
                nonlocal submitted, billing_gap
                if kind != "confirm":
                    prior = snapshot(idle=True)
                    stop = budget_stop(before, prior, budget_usd, submitted)
                    if stop:
                        raise SessionError(stop)
                    submitted += 1
                result = exchange(ws, len(turns) + 1, question, fresh_frame)
                turn = {"turnId": len(turns) + 1, "file": page_name, "kind": kind, "question": question, **result}
                turns.append(turn)
                if kind != "confirm":
                    turn["receipt"] = None  # Keep the submission visible if the next health read fails.
                    after = snapshot()
                    turn["receipt"] = call_receipt(prior, after, model)
                    if turn["completed"] and not complete_reply_usage(turn["receipt"]):
                        billing_gap = True
                    if budget_usd is not None:
                        if turn["receipt"] is None or billing_gap:
                            raise SessionError(f"Expected one priced call for {kind}.")
                        outcomes = operation_outcomes(prior, after)
                        if not successful_operations(outcomes, pages=int(kind == "read"), guided=int(kind == "guided")):
                            raise SessionError(f"The {kind} operation did not succeed once.")
                if not turn["completed"]:
                    raise SessionError(f"The {kind} reply did not complete.")
                return turn

            for index, case in enumerate(cases):
                page_name = case["file"]
                views = varied_views(fixture_path(directory, page_name))
                if index == 0:
                    present(ws, views)
                read, confirm, *questions = _page_prompts(case, index, profile)
                reading = ask(
                    "read",
                    read,
                    views[0] if index else None,
                )
                reading["matched"] = reading["speech"] == [f"I read {case['expected']}. Is that right?"]
                reading["expectedReadback"] = case["expected"]
                if not reading["matched"]:
                    raise SessionError("Readback differed from the fixture.")
                ask("confirm", confirm)
                for number, question in enumerate(questions):
                    present(ws, views)
                    reply = ask("guided", question)
                    if number == 0:
                        reply["expectedFirstStep"] = case["firstStep"]
                        reply["matchedFirstStep"] = matches_first_step(reply["speech"], case)
            ws.send(json.dumps({"type": "end"}))
    except SessionError as error:
        errors.append({"file": page_name, "message": str(error)})
    except (KeyError, OSError, TypeError, ValueError, WebSocketException):
        errors.append({"file": page_name, "message": "Lost the lesson connection or measurement data."})
    try:
        final = snapshot(idle=True)
    except (KeyError, OSError, TypeError, ValueError):
        errors.append({"message": "Final usage unavailable."})

    observed = final if final is not None else latest
    calls = observed["providerCalls"] - before["providerCalls"]
    unpriced = observed["unpricedCalls"] - before["unpricedCalls"]
    first_tokens, last_tokens = before.get("pricedTokens"), observed.get("pricedTokens")
    tokens = None
    if type(first_tokens) is int and type(last_tokens) is int and 0 <= first_tokens <= last_tokens:
        tokens = last_tokens - first_tokens
    priced_usd = round(observed["estimatedUsd"] - before["estimatedUsd"], 9)
    outcomes = operation_outcomes(before, final)
    steps = [turn for turn in turns if "matchedFirstStep" in turn]
    matched = sum(turn["matchedFirstStep"] for turn in steps)
    guided = sum(turn["kind"] == "guided" and turn["completed"] for turn in turns)
    reads = sum(turn.get("matched", False) for turn in turns)
    if final is not None:
        if calls != 15 or unpriced:
            errors.append(
                {
                    "message": f"Expected 15 fully priced provider calls; observed {calls} calls, {unpriced} unpriced"
                }
            )
        if not successful_operations(outcomes, pages=3, guided=12):
            errors.append({"message": "Expected 3 successful page reads and 12 successful guided replies"})
    receipts = [turn["receipt"] for turn in turns if turn.get("receipt") is not None]
    usage_complete = not billing_gap and reconciled_usage(before, final, receipts, submitted)
    if not usage_complete:
        errors.append({"message": "Per-call billing or final usage is incomplete."})
    complete = not errors and reads == len(PAGE_FILES) and guided == len(PAGE_FILES) * len(QUESTIONS)
    status = "incomplete"
    if complete:
        if matched != 3:
            status = "first-step mismatch"
        elif priced_usd > SESSION_TARGET_USD:
            status = "session cost target missed"
        elif budget_usd is not None and priced_usd > budget_usd:
            status = "run budget exceeded"
        else:
            status = "complete"
    return {
        "status": status, "conditions": conditions, "profile": profile,
        "reviewStatus": "pending human review", "sessionCostTargetUsd": SESSION_TARGET_USD,
        "runBudgetUsd": budget_usd,
        "model": model,
        "correctReadbacks": reads,
        "completedGuidedTurns": guided,
        "firstStepsScored": len(steps),
        "matchedFirstSteps": matched,
        "medianReadFirstReplyMs": median_time(turns, "read", "firstReplyMs"),
        "medianCompleteReadbackMs": median_time(turns, "read", "completeReplyMs"),
        "medianGuidedFirstReplyMs": median_time(turns, "guided", "firstReplyMs"),
        "medianCompleteGuidedMs": median_time(turns, "guided", "completeReplyMs"),
        "providerCalls": calls,
        "usageComplete": usage_complete,
        "unpricedCalls": unpriced,
        "outcomes": outcomes,
        "pricedTokens": tokens,
        "pricedTokenCounts": sum_token_counts(receipts) if usage_complete else None,
        "pricedPortionUsd": priced_usd,
        "estimatedSessionUsd": priced_usd if complete else None,
        "turns": turns,
        "errors": errors,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=Path, default=ROOT / "data/eval/pages")
    parser.add_argument("--profile", choices=PROFILES, default="core",
                        help="Choose the original session or the algebraic fraction, one-step equation and ratio session.")
    parser.add_argument("--budget-usd", type=positive_budget, required=True,
                        help="Stop before the next provider call when reported spend reaches this limit. A submitted call can exceed it.")
    options = parser.parse_args()
    try:
        cases = profile_cases(options.profile, options.pages)
        with local_server() as address:
            result = evaluate(address, options.pages, cases, options.budget_usd)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        result = {
            "status": "incomplete",
            "errors": [{"message": "Could not prepare or measure the continuous session."}],
            "estimatedSessionUsd": None,
        }
    print(json.dumps(result, indent=2))
    return {"complete": 0, "key required": 2}.get(result["status"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
