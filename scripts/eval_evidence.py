"""Evidence shared by the synthetic tutoring benchmarks."""

import hashlib
import json
import math
import re
import sys
from datetime import UTC, datetime

if __package__:
    from .local_server import ROOT
else:
    from local_server import ROOT

# The script entry points also work when launched as python scripts/eval_*.py.
if not __package__:
    sys.path.insert(0, str(ROOT))
from src.ai import telemetry

PAGE_NAMES = {f"page-{index:02}.jpg" for index in range(1, 21)}


def _unique(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate field in the evaluation evidence.")
    return result


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Expected finite numbers in the evaluation evidence.")
    return number


def read_json(path, *, root=dict):
    """Never let duplicate keys or overflowing numbers silently change a decision."""
    try:
        value = json.loads(path.read_bytes(), object_pairs_hook=_unique, parse_float=_finite, parse_constant=_finite)
    except (OSError, RecursionError):
        raise ValueError(f"Missing or unreadable {path.name}.") from None
    if not isinstance(value, root):
        raise TypeError(f"Unexpected document type in {path.name}.")
    return value


def fixture_path(directory, filename, *, manifest=False):
    allowed = {"manifest.json"} if manifest else PAGE_NAMES
    if not isinstance(filename, str) or filename not in allowed:
        raise ValueError("Unexpected synthetic fixture filename.")
    root = directory.resolve()
    path = root / filename
    if path.is_symlink() or not path.is_file():
        raise ValueError("The synthetic fixture must be a file inside its fixture directory.")
    return path


def read_manifest(directory):
    cases = read_json(fixture_path(directory, "manifest.json", manifest=True), root=list)
    validate_pages(cases)
    for case in cases:
        fixture_path(directory, case["file"])
    return cases


def validate_pages(cases):
    if (not isinstance(cases, list) or len(cases) != 20 or any(not isinstance(case, dict)
            or not isinstance(case.get("file"), str) for case in cases) or {case["file"] for case in cases} != PAGE_NAMES):
        raise ValueError("Provide the 20 distinct synthetic worksheets page-01.jpg through page-20.jpg.")
    for case in cases:
        if (not all(isinstance(case.get(field), str) and case[field].strip() for field in ("query", "expected", "firstStep"))
                or not re.fullmatch(r"(?:multiply|divide|add|subtract) [1-9]\d*", case["firstStep"])):
            raise ValueError("Each synthetic worksheet needs its prompt, readback and expected first step.")


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def candidate_fingerprint():
    sources = sorted([
        *ROOT.glob("scripts/eval*.py"), ROOT / "scripts/local_server.py",
        *ROOT.glob("src/**/*.py"), *ROOT.glob("data/curriculum/**/*.json"),
        ROOT / "requirements.txt", ROOT / "constraints.txt",
    ])
    return fingerprint([[str(path.relative_to(ROOT)), hashlib.sha256(path.read_bytes()).hexdigest()] for path in sources])


def fixture_fingerprint(directory, cases):
    evidence = []
    for case in cases:
        image = fixture_path(directory, case["file"]).read_bytes()
        evidence.append([case, hashlib.sha256(image).hexdigest()])
    return fingerprint(evidence)


def utc_now():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def pricing(model):
    rates = telemetry.RATES.get(model)
    if (not isinstance(rates, (tuple, list)) or len(rates) != len(telemetry.TOKEN_CATEGORIES)
            or not all(type(rate) in (int, float) and 0 < rate <= sys.float_info.max for rate in rates)):
        raise ValueError("No complete pricing is configured for this model. No lesson was opened.")
    return dict(zip(telemetry.TOKEN_CATEGORIES, rates, strict=True))


def run_conditions(directory, cases, model, workload, prompts):
    prices = pricing(model)
    return {
        "startedUtc": utc_now(),
        "workload": workload,
        "model": model,
        "fixtureSha256": fixture_fingerprint(directory, cases),
        "promptSha256": fingerprint(prompts),
        "camera": "synthetic JPEG over loopback",
        "evaluatorAndTutorSha256": candidate_fingerprint(),
        "timing": "recognized text to server reply events",
        "priceUnits": "USD per million tokens",
        "pricing": prices,
        "priceTableSha256": fingerprint(telemetry.RATES),
        "priceTableDescription": telemetry.__doc__,
    }


def positive_budget(value):
    if type(value) not in (str, int, float):
        raise ValueError("Use a positive finite USD budget.")
    try:
        amount = float(value)
    except OverflowError:
        raise ValueError("Use a positive finite USD budget.") from None
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("Use a positive finite USD budget.")
    return amount


def spend(before, after):
    return {
        "providerCalls": after["providerCalls"] - before["providerCalls"],
        "unpricedCalls": after["unpricedCalls"] - before["unpricedCalls"],
        "pricedPortionUsd": round(after["estimatedUsd"] - before["estimatedUsd"], 9),
    }


def operation_outcomes(before, after):
    """Count page and guidance outcomes within this workload's telemetry window."""
    result = {}
    for operation in ("page", "guided"):
        try:
            start = before["operations"][operation]["outcomes"]
            end = after["operations"][operation]["outcomes"]
        except (KeyError, TypeError):
            return None
        if not all(isinstance(row, dict) and row.keys() == set(telemetry.OUTCOMES) for row in (start, end)):
            return None
        if any(type(start[k]) is not int or type(end[k]) is not int or not 0 <= start[k] <= end[k] for k in start):
            return None
        result[operation] = {k: end[k] - start[k] for k in start}
    return result


def successful_operations(outcomes, *, pages, guided):
    if not isinstance(outcomes, dict) or outcomes.keys() != {"page", "guided"}:
        return False
    for operation, successes in (("page", pages), ("guided", guided)):
        expected = dict.fromkeys(telemetry.OUTCOMES, 0) | {"success": successes}
        row = outcomes[operation]
        if row != expected or any(type(value) is not int for value in row.values()):
            return False
    return True


def valid_receipt(receipt, model):
    """Reprice one submitted call using the same five disjoint categories as the server."""
    if not isinstance(receipt, dict) or set(receipt) != {"pricedTokens", "pricedTokenCounts", "pricedPortionUsd"}:
        return False
    counts = receipt["pricedTokenCounts"]
    usd = telemetry.cost_from_counts(model, counts)
    return (usd is not None and usd > 0 and sum(counts.values()) > counts["textOutput"]
            and type(receipt["pricedTokens"]) is int and receipt["pricedTokens"] == sum(counts.values())
            and type(receipt["pricedPortionUsd"]) in (int, float)
            and receipt["pricedPortionUsd"] == round(usd, 9))


def complete_reply_usage(receipt):
    """A successful worksheet response consumed text and images and returned text."""
    if receipt is None:
        return False
    counts = receipt["pricedTokenCounts"]
    return (counts["textInput"] + counts["cachedTextInput"] > 0
            and counts["imageInput"] + counts["cachedImageInput"] > 0 and counts["textOutput"] > 0)


def sum_token_counts(receipts):
    return {key: sum(r["pricedTokenCounts"][key] for r in receipts) for key in telemetry.TOKEN_CATEGORIES}


def reconciled_usage(before, after, receipts, submitted):
    if len(receipts) != submitted:
        return False
    counts = sum_token_counts(receipts)
    return usage_matches(before, after, {"providerCalls": submitted, "unpricedCalls": 0,
                                        "pricedTokens": sum(counts.values()), "pricedTokenCounts": counts,
                                        "pricedPortionUsd": round(math.fsum(r["pricedPortionUsd"] for r in receipts), 9)})


def usage_matches(before, after, report):
    """Check receipts and workload totals against independent server counters."""
    if not cumulative_usage(before, after):
        return False
    for key, value in spend(before, after).items():
        if type(report.get(key)) not in (int, float) or report[key] != value:
            return False
    for sample in (before, after, report):
        parts = sample.get("pricedTokenCounts")
        if (not isinstance(parts, dict) or parts.keys() != set(telemetry.TOKEN_CATEGORIES) or type(sample.get("pricedTokens")) is not int
                or any(type(n) is not int or n < 0 for n in parts.values()) or sum(parts.values()) != sample["pricedTokens"]):
            return False
    return not report["unpricedCalls"] and all(
        after["pricedTokenCounts"][k] - before["pricedTokenCounts"][k] == n for k, n in report["pricedTokenCounts"].items()
    )


def call_receipt(before, after, model):
    """An isolated benchmark must observe exactly one fully priced provider call."""
    try:
        for sample in (before, after):
            counts = sample["pricedTokenCounts"]
            if (telemetry.cost_from_counts(model, counts) is None
                    or any(type(sample[key]) is not int or sample[key] < 0
                           for key in ("pricedTokens", "providerCalls", "unpricedCalls"))
                    or sum(counts.values()) != sample["pricedTokens"]
                    or sample["unpricedCalls"] > sample["providerCalls"]
                    or type(sample["estimatedUsd"]) not in (int, float) or sample["estimatedUsd"] < 0):
                return None
        delta = spend(before, after)
        if delta["providerCalls"] != 1 or delta["unpricedCalls"]:
            return None
        receipt = {"pricedTokenCounts": {k: after["pricedTokenCounts"][k] - before["pricedTokenCounts"][k]
                                         for k in telemetry.TOKEN_CATEGORIES},
                   "pricedTokens": after["pricedTokens"] - before["pricedTokens"],
                   "pricedPortionUsd": delta["pricedPortionUsd"]}
        return receipt if valid_receipt(receipt, model) else None
    except (KeyError, TypeError, OverflowError):
        return None


def budget_stop(before, after, limit, submitted=None):
    if limit is None:
        return None
    used = spend(before, after)
    if used["unpricedCalls"] or (submitted is not None and used["providerCalls"] != submitted):
        return "Budget monitoring stopped because usage for a submitted call is unknown."
    if used["pricedPortionUsd"] >= limit:
        return "Observed spend reached the run budget. No further calls were submitted."
    return None


def cumulative_usage(previous, observed):
    """Can this snapshot update the cumulative, known spend? Token evidence is checked per call."""
    for snapshot in (previous, observed):
        if not isinstance(snapshot, dict):
            return False
        calls, unpriced = snapshot.get("providerCalls"), snapshot.get("unpricedCalls")
        usd = snapshot.get("estimatedUsd")
        if (type(calls) is not int or type(unpriced) is not int or not 0 <= unpriced <= calls
                or type(usd) not in (int, float) or not 0 <= usd <= sys.float_info.max):
            return False
    return all(observed[k] >= previous[k] for k in ("providerCalls", "unpricedCalls", "estimatedUsd"))
