"""Replay scored speech, response times and token receipts without opening a lesson."""

import math
import statistics
import sys

if __package__:
    from . import eval_pages, eval_session
    from .eval_evidence import (
        complete_reply_usage,
        fingerprint,
        successful_operations,
        sum_token_counts,
        valid_receipt,
    )
else:
    import eval_pages
    import eval_session
    from eval_evidence import (
        complete_reply_usage,
        fingerprint,
        successful_operations,
        sum_token_counts,
        valid_receipt,
    )

from src.ai.worksheet import page_skill


def require(condition, message):
    if not condition:
        raise ValueError(message)


def amount(value):
    return type(value) in (int, float) and 0 <= value <= sys.float_info.max


def positive(value):
    return amount(value) and value > 0


def _spoken(words):
    return isinstance(words, list) and words and all(isinstance(line, str) and line.strip() for line in words)


def _check_summary(report, expected):
    # JSON distinguishes booleans, integers and floats that Python compares as equal.
    if fingerprint({key: report[key] for key in expected}) != fingerprint(expected):
        raise ValueError("Recorded summary disagrees with the underlying observations.")


def _usage(report, receipts, *, completed=True):
    require(all(valid_receipt(r, report["model"]) and (not completed or complete_reply_usage(r)) for r in receipts),
            "Invalid token counts or call price.")
    counts = sum_token_counts(receipts)
    totals = {"providerCalls": len(receipts), "pricedTokens": sum(counts.values()), "pricedTokenCounts": counts,
              "pricedPortionUsd": round(math.fsum(r["pricedPortionUsd"] for r in receipts), 9)}
    _check_summary(report, {**totals, "unpricedCalls": 0, "usageComplete": True})
    return totals


def billed_usage(report, name):
    """Replay even an unsuccessful attempt without assuming every submitted call produced speech."""
    receipts = []
    if name == "pages":
        for row in report["observations"]:
            require(isinstance(row, dict), "Invalid page evidence.")
            for kind in ("read", "guided"):
                key = kind + "Receipt"
                if key in row or kind + "Completed" in row:
                    receipt = row[key]
                    require(isinstance(receipt, dict) and row[kind + "Usd"] == receipt["pricedPortionUsd"],
                            "Page charge and receipt disagree.")
                    receipts.append(receipt)
    else:
        for turn in report["turns"]:
            require(isinstance(turn, dict) and turn["kind"] in ("read", "guided", "confirm"), "Invalid lesson evidence.")
            if turn["kind"] != "confirm":
                receipts.append(turn["receipt"])
            else:
                require("receipt" not in turn, "Unexpected charge on a local confirmation.")
    return _usage(report, receipts, completed=False)


def check_pages(report, cases):
    rows = report["observations"]
    require(isinstance(rows, list) and len(rows) == len(cases) == 20, "Missing page observations.")
    reads, guides, times, guided_times, receipts, misses = [], [], [], [], [], []
    by_skill = {}
    for row, case in zip(rows, cases, strict=True):
        require(isinstance(row, dict) and row["file"] == case["file"] and row["readCompleted"] is True,
                "Missing or misplaced readback.")
        require(_spoken(row["readback"]), "Missing spoken readback.")
        require(amount(row["readMs"]) and positive(row["readUsd"]), "Invalid page timing or billing.")
        times.append(row["readMs"])
        reads.append(row["readUsd"])
        receipts.append(row["readReceipt"])
        skill = by_skill.setdefault(page_skill(case["expected"]), {"pages": 0, "exact": 0})
        skill["pages"] += 1
        if row["readback"] != [f"I read {case['expected']}. Is that right?"]:
            require(not any(k.startswith("guided") or k == "firstStep" for k in row),
                    "Short benchmark quality requires guidance only after an exact readback.")
            misses.append({"file": case["file"], "expected": case["expected"], "speech": row["readback"]})
            continue
        skill["exact"] += 1
        require(row.get("guidedCompleted") is True and positive(row.get("guidedUsd")), "Missing priced guidance.")
        require(amount(row["guidedMs"]), "Invalid guided timing.")
        require(eval_pages.matches_first_step(row["firstStep"], case), "First-step speech missed the answer key.")
        guides.append(row["guidedUsd"])
        guided_times.append(row["guidedMs"])
        receipts.append(row["guidedReceipt"])
    require(len(guides) >= 18 and report["pageErrors"] == [] and report["stopped"] is None,
            "Short benchmark missed quality targets.")
    require(successful_operations(report.get("outcomes"), pages=20, guided=len(guides)),
            "Unsuccessful or missing short benchmark outcomes.")
    require(statistics.median(times) < 2500, "Median readback missed the latency target.")
    projected = eval_pages.projected_cost(reads, guides)
    require(projected <= .35, "Projected lesson cost exceeded USD 0.35.")
    usage = _usage(report, receipts)
    for row in rows:
        for kind in ("read", "guided"):
            if kind + "Receipt" in row:
                require(row[kind + "Receipt"]["pricedPortionUsd"] == row[kind + "Usd"],
                        "Call price differs from the submitted receipt.")
    timing = {"medianReadMs": statistics.median(times), "p95ReadMs": eval_pages.p95(times),
              "medianGuidedMs": statistics.median(guided_times), "p95GuidedMs": eval_pages.p95(guided_times)}
    _check_summary(report, {**timing, "pagesRun": 20, "timedReads": 20, "errors": 0, "missedFirstSteps": [],
                            "missedReadbacks": misses, "correctReadbacks": len(guides), "matchedFirstSteps": len(guides),
                            "pricedGuidedTurns": len(guides), "pageReadsPerLesson": 3, "guidedTurnsPerLesson": 12,
                            "estimatedUsdPer15Minutes": projected})
    return {**usage, **timing, "exactReadbacks": len(guides), "readbacksBySkill": by_skill,
            "missedPages": [row["file"] for row in misses], "estimatedUsdPer15Minutes": projected}


def _check_turn(turn, index, case, question):
    offset = index % 6
    kind = ("read", "confirm", "guided", "guided", "guided", "guided")[offset]
    require(isinstance(turn, dict) and type(turn["turnId"]) is int and turn["turnId"] == index + 1
            and turn["file"] == case["file"] and turn["kind"] == kind and turn["question"] == question
            and turn["completed"] is True and _spoken(turn["speech"]) and "notice" not in turn,
            "Missing or misplaced session evidence.")
    require(amount(turn["firstReplyMs"]) and amount(turn["completeReplyMs"])
            and turn["firstReplyMs"] <= turn["completeReplyMs"], "Invalid session timing.")
    require(("receipt" in turn) == (kind != "confirm"), "Expected receipts only for provider calls.")
    for key in ("matchedFirstStep", "expectedFirstStep"):
        require((key in turn) == (offset == 2), "Misplaced first-step evidence.")
    for key in ("matched", "expectedReadback"):
        require((key in turn) == (offset == 0), "Misplaced readback evidence.")
    if offset == 0:
        require(turn["speech"] == [f"I read {case['expected']}. Is that right?"]
                and turn["expectedReadback"] == case["expected"] and turn["matched"] is True, "Incorrect session readback.")
    if offset == 2:
        require(turn["expectedFirstStep"] == case["firstStep"] and turn["matchedFirstStep"] is True
                and eval_pages.matches_first_step(turn["speech"], case), "Incorrect session first step.")


def session_metrics(report, cases, name):
    require(report["profile"] == name and report["errors"] == [], "Session profile or completion disagrees.")
    require(type(report["pricedTokens"]) is int and report["pricedTokens"] > 0
            and positive(report["pricedPortionUsd"]) and report["providerCalls"] == 15
            and report["estimatedSessionUsd"] == report["pricedPortionUsd"]
            and report["pricedPortionUsd"] <= eval_session.SESSION_TARGET_USD, "Session usage or cost missed the target.")
    turns = report["turns"]
    require(isinstance(turns, list) and len(turns) == 18, "Missing session turns.")
    prompts = eval_session.profile_prompts(cases, name)
    for index, (turn, question) in enumerate(zip(turns, prompts, strict=True)):
        _check_turn(turn, index, cases[index // 6], question)
    require(successful_operations(report.get("outcomes"), pages=3, guided=12),
            "Unsuccessful or missing session outcomes.")
    usage = _usage(report, [turn["receipt"] for turn in turns if turn["kind"] != "confirm"])
    timing = {}
    for kind, first, completed in (("read", "ReadFirstReplyMs", "CompleteReadbackMs"),
                                    ("guided", "GuidedFirstReplyMs", "CompleteGuidedMs")):
        for field, label in (("firstReplyMs", first), ("completeReplyMs", completed)):
            values = [turn[field] for turn in turns if turn["kind"] == kind]
            timing["median" + label] = statistics.median(values)
            timing["p95" + label] = eval_pages.p95(values)
    _check_summary(report, {**{k: v for k, v in timing.items() if k.startswith("median")},
                            "correctReadbacks": 3, "completedGuidedTurns": 12, "firstStepsScored": 3,
                            "matchedFirstSteps": 3, "sessionCostTargetUsd": eval_session.SESSION_TARGET_USD})
    return {**usage, **timing, "exactReadbacks": 3, "estimatedSessionUsd": usage["pricedPortionUsd"]}
