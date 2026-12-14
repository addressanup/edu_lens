"""Measure, rehearse or qualify the three synthetic tutoring workloads on one model."""

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

if __package__:
    from . import eval_evidence as evidence
    from . import eval_pages, eval_review, eval_session
    from .eval_qualification import (
        amount,
        billed_usage,
        positive,
        require,
        session_metrics,
    )
    from .eval_qualification import check_pages as _check_pages
    from .local_server import ROOT, local_server
else:
    import eval_evidence as evidence
    import eval_pages
    import eval_review
    import eval_session
    from eval_qualification import (
        amount,
        billed_usage,
        positive,
        require,
        session_metrics,
    )
    from eval_qualification import check_pages as _check_pages
    from local_server import ROOT, local_server

from src.ai.telemetry import RATES

PAGES = ROOT / "data/eval/pages"
# The original 20 synthetic JPEGs, ordered questions and scoring keys. Review any change before submitting it.
FIXTURE_SHA256 = "22bc15a7173a2cddf35d6d56ba60cc7279ccfdb9773f2cc7e524028a2d2805f4"
WORKLOADS = ("pages", "core", "additional")
FORMAT = 2
INVALID_DATA = (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError)


def _write(path, value):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    pending.replace(path)


def _cases():
    pages = evidence.read_manifest(PAGES)
    require(evidence.fixture_fingerprint(PAGES, pages) == FIXTURE_SHA256, "The synthetic benchmark fixtures changed.")
    by_name = {case["file"]: case for case in pages}
    return {"pages": pages, **{name: [by_name[file] for file in files] for name, files in eval_session.PROFILES.items()}}


def _timestamp(value):
    require(isinstance(value, str), "Missing run time.")
    stamp = datetime.fromisoformat(value)
    require(stamp.tzinfo == UTC and stamp.isoformat(timespec="microseconds") == value, "Expected a precise UTC run time.")
    return stamp


def preview(model):
    """Display the pricing assumptions and fixed workload before starting any server."""
    cases = _cases()
    pages = cases["pages"]
    conditions = evidence.run_conditions(PAGES, pages, model, "20-independent-pages", eval_pages.page_prompts(pages))
    keys = ("model", "fixtureSha256", "evaluatorAndTutorSha256", "pricing", "priceUnits", "priceTableSha256",
            "priceTableDescription")
    return {**{k: conditions[k] for k in keys}, "status": "preview", "accountRatesVerified": False,
            "independentPages": len(pages), "continuousProfiles": list(eval_session.PROFILES),
            "maxProviderCalls": 2 * len(pages) + sum(len(cases[p]) * (1 + len(eval_session.QUESTIONS))
                                                     for p in eval_session.PROFILES)}


def _check_conditions(report, cases, name, record):
    if name == "pages":
        expected = evidence.run_conditions(PAGES, cases, record["model"], "20-independent-pages", eval_pages.page_prompts(cases))
    else:
        expected = evidence.run_conditions(PAGES, cases, record["model"], f"continuous-{name}",
                                           eval_session.profile_prompts(cases, name))
        expected["reviewRubric"] = {"version": eval_review.RUBRIC_VERSION, "criteria": eval_review.CRITERIA}
    actual = report["conditions"]
    expected.update(environment=record["environment"], runId=record["runId"], startedUtc=actual["startedUtc"])
    require(evidence.fingerprint(actual) == evidence.fingerprint(expected),
            "Run, prompts, fixtures, prices or candidate differ from the expected conditions.")
    require(report["model"] == record["model"], "Unexpected model.")
    return _timestamp(actual["startedUtc"])


def _same_server(state, record):
    return (isinstance(state, dict) and state.get("glasses_model") == record["model"]
            and state.get("evaluationMode", "live") == record["environment"])


def _workload(address, directory, record, name, cases, start):
    """Record partial spend before interpreting the workload's final status."""
    path = directory / "measurement.json"
    previous = record["pricedPortionUsd"]
    remaining = round(record["budgetUsd"] - previous, 9)
    require(remaining > 0, "The shared budget is exhausted.")
    record.update(usageComplete=False, activeWorkload=name)
    _write(path, record)

    def checkpoint(usage):
        value = usage["pricedPortionUsd"]
        require(amount(value), "Invalid spend checkpoint.")
        observed = round(previous + value, 9)
        if observed > record["pricedPortionUsd"]:
            record["pricedPortionUsd"] = observed
            _write(path, record)

    evaluator = eval_pages.evaluate if name == "pages" else eval_session.evaluate
    try:
        result = evaluator(address, PAGES, cases, remaining, on_usage=checkpoint)
    except (*INVALID_DATA, RuntimeError):
        result = {"status": "incomplete", "error": "Workload interrupted before its final report."}
    if isinstance(result.get("conditions"), dict):
        result["conditions"]["runId"] = record["runId"]
    _write(directory / f"{name}.json", result)
    record["workloads"][name] = {"reportSha256": evidence.fingerprint(result), "status": result["status"],
                                 "runBudgetUsd": remaining}
    returned = result.get("pricedPortionUsd")
    if amount(returned):
        checkpoint(result)
    end = eval_pages.health(address)
    require(evidence.cumulative_usage(start["telemetry"], end["telemetry"]), "Final usage unavailable.")
    observed = evidence.spend(start["telemetry"], end["telemetry"])
    checkpoint(observed)
    record["usageComplete"] = (result.get("usageComplete") is True and _same_server(end, record)
                               and evidence.usage_matches(start["telemetry"], end["telemetry"], result)
                               and round(previous + returned, 9) == record["pricedPortionUsd"])
    record.pop("activeWorkload")
    _write(path, record)
    require(record["usageComplete"], "Complete billing data is unavailable.")
    require(record["pricedPortionUsd"] <= record["budgetUsd"], "The last submitted call exceeded the shared budget.")
    require(result["status"] == ("pass" if name == "pages" else "complete"), f"{name} missed its measurement target.")
    require(result.get("runBudgetUsd") == remaining, "Unexpected workload budget.")
    _check_conditions(result, cases, name, record)
    if name == "pages":
        _check_pages(result, cases)
    else:
        session_metrics(result, cases, name)
    return end


def measure(directory, model, budget, *, rehearsal=False):
    budget = evidence.positive_budget(budget)
    evidence.pricing(model)
    cases = _cases()
    directory.mkdir(parents=True, exist_ok=False)
    record = {"format": FORMAT, "model": model, "environment": "simulated" if rehearsal else "live",
              "runId": uuid4().hex, "startedUtc": evidence.utc_now(), "evaluatorAndTutorSha256": evidence.candidate_fingerprint(),
              "budgetUsd": budget, "pricedPortionUsd": 0, "usageComplete": True, "status": "incomplete", "workloads": {}}
    path = directory / "measurement.json"
    _write(path, record)
    options = {"EDULENS_REALTIME_MODEL": model}
    if rehearsal:
        options.update(application="scripts.eval_rehearsal:app", OPENAI_API_KEY="", PYTHON_DOTENV_DISABLED="1")
    try:
        with local_server(**options) as address:
            start = eval_pages.health(address)
            require(_same_server(start, record), "Unexpected model or evaluation environment.")
            require(start.get("glasses_key_configured") is (not rehearsal),
                    "A live run requires a provider key. A rehearsal runs without one.")
            for name in WORKLOADS:
                require(evidence.candidate_fingerprint() == record["evaluatorAndTutorSha256"] and cases == _cases(),
                        "The candidate changed during measurement.")
                start = _workload(address, directory, record, name, cases[name], start)
            record["status"] = "rehearsal complete" if rehearsal else "awaiting reviews"
    except ValueError as error:
        record["error"] = str(error)
    except (*INVALID_DATA, RuntimeError):
        record["error"] = "Measurement interrupted or required evidence missing."
    record["finishedUtc"] = evidence.utc_now()
    _write(path, record)
    return record


def attempt_history(directory, record):
    """Reconcile a failed retry, including partial work, independently of the reviewer and quality thresholds."""
    require(record["format"] == FORMAT and positive(record["budgetUsd"]) and record["usageComplete"] is True
            and "activeWorkload" not in record and isinstance(record["workloads"], dict), "Incomplete run or billing.")
    cases = _cases()
    names = WORKLOADS[:len(record["workloads"])]
    require(set(names) == set(record["workloads"]) == {n for n in WORKLOADS if (directory / f"{n}.json").is_file()},
            "Missing or unexpected workload reports.")
    last = _timestamp(record["startedUtc"])
    end = _timestamp(record["finishedUtc"])
    require(last <= end <= datetime.now(UTC), "Invalid attempt times.")
    total, problems = 0, []
    for name in names:
        report = evidence.read_json(directory / f"{name}.json")
        item = record["workloads"][name]
        stamp = _check_conditions(report, cases[name], name, record)
        require(last <= stamp <= end and evidence.fingerprint(report) == item["reportSha256"]
                and report["status"] == item["status"], "Workload identity changed.")
        require(positive(report["runBudgetUsd"]) and report["runBudgetUsd"] == item["runBudgetUsd"]
                == round(record["budgetUsd"] - total, 9), "Shared budget disagrees.")
        last = stamp
        total = round(total + billed_usage(report, name)["pricedPortionUsd"], 9)
        if name == "pages":
            for field in ("missedReadbacks", "missedFirstSteps", "pageErrors"):
                for row in report[field]:
                    require(isinstance(row, dict), "Invalid page error.")
                    problems.append({"workload": name, "issue": field, "file": row.get("file")})
        else:
            for turn in report["turns"]:
                for field in ("matched", "matchedFirstStep", "completed"):
                    if turn.get(field) is False:
                        problems.append({"workload": name, "issue": field, "turnId": turn["turnId"], "file": turn["file"]})
            review_path = directory / f"{name}-review.json"
            if record["environment"] == "live" and review_path.exists():
                review = eval_review.assess_review(report, evidence.read_json(review_path))
                for failed in review["failedJudgments"]:
                    problems.append({"workload": name, "issue": "review", "turnId": failed["turnId"],
                                     "criterion": failed["criterion"]})
    return total, problems


def _check_session(report, cases, name, review):
    metrics = session_metrics(report, cases, name)
    require(isinstance(review, dict), "Expected a completed review document.")
    result = eval_review.assess_review(report, review)
    if result["failedJudgments"]:
        first = result["failedJudgments"][0]
        raise ValueError(f"Review failed {first['criterion']} on turn {first['turnId']}.")
    require(result["status"] == "session passed review", f"Explanations {result['status']}.")
    return {**metrics, "reviewedExplanations": result["explanations"], "reviewer": result["reviewer"],
            "reviewSha256": evidence.fingerprint(review)}


def replay(directory, model, *, rehearsal=False):
    """A rehearsal can exercise every machine check, but can never become a live qualification."""
    record = evidence.read_json(directory / "measurement.json")
    checked, errors = {}, []
    total = 0
    cases = _cases()
    require(model in RATES and record["model"] == model, "Measured and intended model differ.")
    require(type(record["format"]) is int and record["format"] == FORMAT and positive(record["budgetUsd"]),
            "Invalid measurement format or budget. New measurements are required.")
    require(isinstance(record["workloads"], dict), "Missing workload manifest.")
    expected_environment = "simulated" if rehearsal else "live"
    if record.get("environment") != expected_environment:
        errors.append("Live measurements and simulated rehearsals cannot be interchanged.")
    if record.get("evaluatorAndTutorSha256") != evidence.candidate_fingerprint():
        errors.append("The checkout differs from the candidate that started measurement.")
    if not isinstance(record.get("runId"), str) or not re.fullmatch(r"[a-f0-9]{32}", record["runId"]):
        errors.append("Missing or invalid measurement identifier.")
    try:
        last_time = _timestamp(record["startedUtc"])
        finished = _timestamp(record["finishedUtc"])
        require(last_time <= finished <= datetime.now(UTC), "Run times are out of order.")
    except INVALID_DATA:
        return {"status": "blocked", "model": model, "blockingReasons": errors + ["Missing or inconsistent run times."]}
    for name in WORKLOADS:
        try:
            result = evidence.read_json(directory / f"{name}.json")
            measured = record["workloads"][name]
            require(evidence.fingerprint(result) == measured["reportSha256"], "Measured report was changed or substituted.")
            require(result["status"] == measured["status"] == ("pass" if name == "pages" else "complete"),
                    "Measurement did not pass.")
            stamp = _check_conditions(result, cases[name], name, record)
            require(last_time <= stamp <= finished, "Workload is outside the run or out of order.")
            last_time = stamp
            remaining = round(record["budgetUsd"] - total, 9)
            require(positive(result["runBudgetUsd"]) and positive(measured["runBudgetUsd"])
                    and result["runBudgetUsd"] == measured["runBudgetUsd"] == remaining
                    and positive(result["pricedPortionUsd"]) and result["pricedPortionUsd"] <= remaining,
                    "Budget or usage evidence is incomplete.")
            total = round(total + result["pricedPortionUsd"], 9)
            if name == "pages":
                metrics = _check_pages(result, cases[name])
            elif rehearsal:
                metrics = session_metrics(result, cases[name], name)
            else:
                review = evidence.read_json(directory / f"{name}-review.json")
                metrics = _check_session(result, cases[name], name, review)
            checked[name] = {**metrics, "reportSha256": measured["reportSha256"]}
        except ValueError as error:
            errors.append(f"{name}: {error}")
        except INVALID_DATA:
            errors.append(f"{name}: invalid or missing workload evidence.")
    expected = "rehearsal complete" if rehearsal else "awaiting reviews"
    if (record.get("status") != expected or record.get("usageComplete") is not True or set(record["workloads"]) != set(WORKLOADS)
            or not positive(record.get("pricedPortionUsd")) or total != record["pricedPortionUsd"] or total > record["budgetUsd"]
            or "activeWorkload" in record or "error" in record):
        errors.append("The shared measurement or spend is incomplete.")
    summary = {key: record.get(key) for key in ("model", "environment", "runId", "startedUtc", "finishedUtc", "budgetUsd",
                                                "pricedPortionUsd", "usageComplete", "evaluatorAndTutorSha256")}
    return {**summary, "status": "blocked" if errors else ("rehearsal complete" if rehearsal else "qualified"),
            "measurementSha256": evidence.fingerprint(record), "workloads": checked, "blockingReasons": errors}


def qualify(directory, model):
    return replay(directory, model)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("preview", "measure", "rehearse", "qualify"):
        sub = commands.add_parser(command)
        if command != "preview":
            sub.add_argument("directory", type=Path)
        sub.add_argument("--model", choices=sorted(RATES), required=True)
        if command == "measure":
            sub.add_argument("--budget-usd", type=evidence.positive_budget, required=True)
        if command == "rehearse":
            sub.add_argument("--simulated-budget-usd", type=evidence.positive_budget, default=1.0)
    args = parser.parse_args()
    try:
        if args.command == "preview":
            result = preview(args.model)
        elif args.command == "measure":
            result = measure(args.directory, args.model, args.budget_usd)
        elif args.command == "rehearse":
            result = measure(args.directory, args.model, args.simulated_budget_usd, rehearsal=True)
            if result["status"] == "rehearsal complete":
                result = replay(args.directory, args.model, rehearsal=True)
        else:
            result = qualify(args.directory, args.model)
    except FileExistsError:
        result = {"status": "blocked", "model": args.model, "blockingReasons": ["Use a new results directory."]}
    except ValueError as error:
        result = {"status": "blocked", "model": args.model, "blockingReasons": [str(error)]}
    except INVALID_DATA:
        result = {"status": "blocked", "model": args.model, "blockingReasons": ["Missing or invalid candidate evidence."]}
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["status"] in ("preview", "qualified", "awaiting reviews", "rehearsal complete") else 1


if __name__ == "__main__":
    sys.exit(main())
