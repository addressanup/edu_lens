"""Prepare a private adult-only rehearsal or check its observations and release record offline."""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

from . import pilot_evidence as evidence
from . import pilot_observations as visits
from .eval_evidence import fingerprint
from .verification_report import read_job, same_json

PREPARATION = {
    "twoAdults": "An adult operates the app and a second adult observes.",
    "fictionalPage": "The desk is clear. Only a made-up worksheet will be in view.",
    "isolatedRecords": "The test server and both disposable records are separate from real records.",
    "stopPlan": "Both adults know how to end capture and who can help if a problem occurs.",
    "dataHandling": "Access, retention, export cleanup and deletion have been agreed.",
    "setupMatched": "The app, device, accessibility settings and connection match the agreed setup.",
}
ROUTES = {"silent": "Text only", "speaker": "Phone speaker", "headphones": "Headphones", "glasses": "Glasses"}
CONNECTIONS = {"usb": "USB connection", "local-network": "Local network"}
LEADS = ("engineering", "learning", "pilot")
CONFIRMATIONS = (
    "independentReviews", "safeguardingAndSupport", "supervisionAndPermissions", "accessRetentionAndDeletion",
    "deviceAndAccessibility", "allEnabledModesQualified", "modelRatesAndBudget", "signerAndInstalledHistory",
    "representativeRecoveryCompared", "exceptionsResolved", "scopeAndStopRules",
)
STOP = "stop and recover"
LIMITED = "limited supervised pilot"
HOLD = "hold"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid options. Use --help to see the required inputs.\n")


def preparation(candidate):
    result = PREPARATION.copy()
    if candidate["model"] != "local-practice":
        result["budgetApproved"] = "The live model, account rates and spending limit have been approved."
    return result


def blank(candidate):
    return {"format": 1, "rehearsalId": candidate["rehearsalId"], "candidateSha256": fingerprint(candidate),
            "preparation": dict.fromkeys(preparation(candidate)), "audioRoute": None, "connection": None,
            "visits": visits.template()}


def decision_template(basis):
    return {"format": 1, "basisSha256": basis, "decision": HOLD, "decidedOn": None, "nextReview": None,
            "signedRecordSha256": None, "reviewedBy": dict.fromkeys(LEADS), "confirmed": dict.fromkeys(CONFIRMATIONS)}


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected a calendar date.")
    return date.fromisoformat(value)


def _approved(review, basis, today, last_visit, signed_digest):
    """A recorded lead decision is never inferred from successful automation."""
    expected = decision_template(basis)
    if not isinstance(review, dict) or set(review) != set(expected):
        return False
    try:
        return (review["decision"] == LIMITED and review["basisSha256"] == basis
                and type(review["format"]) is int and review["format"] == 1
                and same_json(review["reviewedBy"], dict.fromkeys(LEADS, True))
                and same_json(review["confirmed"], dict.fromkeys(CONFIRMATIONS, True))
                and isinstance(review["signedRecordSha256"], str)
                and bool(re.fullmatch("[a-f0-9]{64}", review["signedRecordSha256"]))
                and review["signedRecordSha256"] == signed_digest
                and last_visit <= _date(review["decidedOn"]) <= today < _date(review["nextReview"]))
    except ValueError:
        return False


def setup_issues(candidate, form, *, include_unfinished=True):
    """Validate the worksheet identity and distinguish missing setup from invalid entries."""
    expected = blank(candidate)
    evidence.require(set(form) == set(expected) and all(same_json(form[key], expected[key])
                     for key in ("format", "rehearsalId", "candidateSha256")))
    ready = form["preparation"]
    evidence.require(isinstance(ready, dict) and set(ready) == set(expected["preparation"])
                     and all(item is None or type(item) is bool for item in ready.values()))
    evidence.require(form["audioRoute"] is None or form["audioRoute"] in ROUTES)
    evidence.require(form["connection"] is None or form["connection"] in CONNECTIONS)
    issues = []
    if include_unfinished:
        issues.extend(f"Still to confirm — {text}" for key, text in preparation(candidate).items() if ready[key] is not True)
        if form["audioRoute"] is None or form["connection"] is None:
            issues.append("Record the audio route and connection.")
    if form["audioRoute"] is not None and (candidate["mode"] == "glasses") != (form["audioRoute"] == "glasses"):
        issues.append("The actual audio route must match the selected lesson mode.")
    return issues


def visit_setup_issues(candidate, form, observations):
    """Check validated observations against the date and audio route of this setup."""
    if observations["status"] == "stop":
        return []
    issues = []
    prepared = datetime.fromisoformat(candidate["preparedAtUtc"])
    if any(row["observedAt"] and datetime.fromisoformat(row["observedAt"]) < prepared for row in form["visits"]):
        issues.append("A visit is dated before this worksheet was prepared.")
    if form["audioRoute"] == "silent" and form["visits"][0]["checks"]["speechCompleted"] is True:
        issues.append("Spoken feedback was recorded on a text-only setup.")
    return issues


def assess(candidate, form, evidence_checks, review, today, signed_digest=None, *, prior_digests=()):
    """Summarize one configuration without copying private observer or lead material."""
    issues = setup_issues(candidate, form)
    observations = visits.assess(form["visits"], today)
    issues.extend(visit_setup_issues(candidate, form, observations))
    if candidate["app"] != "distribution":
        issues.append("This local build is for adult rehearsal only.")
    if candidate["model"] == "local-practice":
        issues.append("Live tutoring was excluded from this rehearsal.")
    for name in evidence.REQUIRED:
        result = evidence_checks.get(name, {})
        digest = result.get("sha256")
        if result.get("status") != "verified" or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            status = "missing" if result.get("status") in (None, "missing") else "blocked"
            issues.append(f"The {name} evidence is {status}.")
    if observations["status"] != "complete":
        issues.extend(observations["issues"])
    # The stop path may have recognized an incident in a damaged row. Never echo unvalidated fields.
    raw = []
    if isinstance(form["visits"], list):
        for row in form["visits"]:
            if not isinstance(row, dict) or row.get("visit") not in tuple(visits.CHECKS):
                continue
            counts = row.get("counts")
            if isinstance(counts, dict):
                raw.append({"visit": row["visit"], "counts": {
                    k: counts[k] if type(counts.get(k)) is int and counts[k] >= 0 else None for k in visits.COUNTS}})
    reviewed = {"candidate": candidate, "form": form, "evidence": evidence_checks}
    if prior_digests:
        reviewed["earlierObservations"] = prior_digests
    basis = fingerprint(reviewed)
    decision = HOLD
    if review.get("decision") == STOP:
        issues.append("The leads recorded a stop.")
        decision = STOP
    elif observations["status"] == "stop":
        decision = STOP
    elif not issues:
        last = max(datetime.fromisoformat(row["observedAt"]).astimezone(UTC).date() for row in form["visits"])
        if _approved(review, basis, today, last, signed_digest):
            decision = LIMITED
        else:
            issues.append("A current decision from the engineering, learning and pilot leads is required.")
    return {"format": 1, "decision": decision, "asOf": today.isoformat(), "basisSha256": basis,
            "candidate": candidate, "visits": raw, "observations": observations, "evidence": evidence_checks,
            "issues": issues, "reviewSha256": fingerprint(review) if review else None}


def _write(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
        stream.write("\n")


def _worksheet_html(candidate):
    from .pilot_worksheet import render

    return render(candidate, blank(candidate), preparation(candidate), ROUTES, CONNECTIONS).encode("utf-8")


def verify_worksheet_html(packet, candidate):
    """Verify the original blank offline worksheet, including its behavior, before using the packet."""
    expected = _worksheet_html(candidate)
    path = packet / "observer.html"
    evidence.require(not path.is_symlink() and path.is_file() and path.stat().st_size == len(expected))
    with path.open("rb") as stream:
        evidence.require(stream.read(len(expected) + 1) == expected)


def _prepare(args):
    candidate = evidence.identify(args.jobs, args.apk, app=args.app, mode=args.mode,
                                  model=args.model, accessibility=args.accessibility)
    candidate["rehearsalId"] = uuid4().hex
    candidate["preparedAtUtc"] = datetime.now(UTC).isoformat(timespec="seconds")
    form = blank(candidate)
    html = _worksheet_html(candidate)
    args.packet.mkdir(mode=0o700)
    _write(args.packet / "candidate.json", candidate)
    _write(args.packet / "observations.json", form)
    with (args.packet / "observer.html").open("xb") as stream:
        stream.write(html)


def read_observation_files(packet, observations=()):
    """Keep every input slot, so an unreadable final draft cannot silently select an earlier form."""
    forms, reasons = [], []
    for path in (packet / "observations.json", *observations):
        try:
            form = read_job(path, {}, limit=65536)
            reasons.extend(visits.stop_reasons(form.get("visits")))
        except evidence.BAD_EVIDENCE:
            form = None
        forms.append(form)
    return forms, list(dict.fromkeys(reasons)), None in forms


def consistent_setup(forms):
    """Blanks in an earlier draft are fine. Recorded observations must describe one setup."""
    for field in ("audioRoute", "connection"):
        values = [form[field] for form in forms if form is not None and form.get(field) is not None]
        if any(not isinstance(value, str) or value != values[0] for value in values):
            return False
    return True


def _stop_observations(forms):
    """Keep recognizable evidence from each copy without adding repeated visits or echoing raw fields."""
    result = []
    for index, form in enumerate(forms):
        if form is None:
            continue
        rows = form.get("visits")
        if not isinstance(rows, list):
            rows = [rows]
        for row in rows:
            reasons = visits.stop_reasons(row)
            if not isinstance(row, dict) or not reasons:
                continue
            counts = row.get("counts")
            count = counts.get("stops") if isinstance(counts, dict) else None
            result.append({"input": index, "visit": row["visit"] if row.get("visit") in tuple(visits.CHECKS) else None,
                           "stops": count if type(count) is int and count >= 0 else None, "issues": reasons})
    return result


def _read_safety_inputs(args):
    forms, reasons, failed = read_observation_files(args.packet, args.observations)
    problems = ["Check each original observation file."] if failed else []
    review = {}
    if args.decision:
        try:
            review = read_job(args.decision, {})
            if review.get("decision") == STOP:
                reasons.append("The leads recorded a stop.")
        except evidence.BAD_EVIDENCE:
            problems.append("Check the original lead decision.")
    workspace_candidate = None
    if args.workspace:
        from . import rehearsal_workspace

        try:
            evidence.require(not args.packet.is_symlink())
            workspace_candidate = read_job(args.packet / "candidate.json", {"format": 1})
            if rehearsal_workspace.stopped(args.workspace, workspace_candidate):
                reasons.append("A stop was recorded in the private rehearsal workspace.")
        except evidence.BAD_EVIDENCE:
            problems.append("Check that the private rehearsal workspace belongs to this packet and is readable.")
    return forms, reasons, problems, review, workspace_candidate


def _apply_stops(result, forms, reasons):
    if reasons:
        result["decision"] = STOP
        result["issues"] = list(dict.fromkeys(reasons + result["issues"]))
        stopped_forms = _stop_observations(forms)
        if stopped_forms:
            result["stopObservations"] = stopped_forms
    return result


def _evaluate(args):
    today = datetime.now(UTC).date()
    forms, reasons, problems, review, workspace_candidate = _read_safety_inputs(args)
    if not consistent_setup(forms):
        problems.append("The worksheets record different audio routes or connections for this rehearsal.")
    try:
        candidate = evidence.verify_packet(args.packet, args.jobs, args.apk)
        evidence.require(workspace_candidate is None or same_json(workspace_candidate, candidate))
        try:
            verify_worksheet_html(args.packet, candidate)
        except evidence.BAD_EVIDENCE:
            problems.append("Restore the original offline worksheet for this build.")
        for earlier in forms[:-1]:
            if earlier is None:
                continue
            try:
                problems.extend(setup_issues(candidate, earlier, include_unfinished=False))
                observations = visits.assess(earlier["visits"], today)
                problems.extend(visit_setup_issues(candidate, earlier, observations))
            except visits.ObservationError as error:
                problems.append(str(error))
            except evidence.BAD_EVIDENCE:
                problems.append("Check that each earlier worksheet belongs to this packet and has its original fields.")
        form = forms[-1]
        evidence.require(form is not None)
        checks = evidence.collect(args.evidence or args.packet / "evidence", candidate, form)
        signed_digest = None
        if args.signed_record and review.get("decision") == LIMITED:
            record = args.signed_record
            try:
                evidence.require(record.is_file() and not record.is_symlink() and record.stat().st_size > 0)
                with record.open("rb") as stream:
                    signed_digest = hashlib.file_digest(stream, "sha256").hexdigest()
            except evidence.BAD_EVIDENCE:
                problems.append("Check the original signed decision record.")
        # A lead decision covers the supplied history, even when the latest totals do not change.
        # Keep the ordinary blank packet plus one download equivalent to that single observation.
        original_blank = blank(candidate)
        prior = [fingerprint(previous) for index, previous in enumerate(forms[:-1])
                 if previous is not None and (index or not same_json(previous, original_blank))]
        result = assess(candidate, form, checks, review, today, signed_digest, prior_digests=prior)
    except visits.ObservationError as error:
        result = {"format": 1, "decision": HOLD, "asOf": today.isoformat(), "issues": [str(error)]}
    except evidence.BAD_EVIDENCE:
        result = {"format": 1, "decision": HOLD, "asOf": today.isoformat(),
                  "issues": ["Check the original files, build identity, visit times and observation fields."]}
    result["issues"] = list(dict.fromkeys(problems + result["issues"]))
    if problems:
        result["decision"] = HOLD
        result.pop("basisSha256", None)
    if reasons:
        return _apply_stops(result, forms, reasons)
    # APK and evidence checks can take time even when they result in a hold.
    latest, late_stops, read_problems, lead, bound = _read_safety_inputs(args)
    if late_stops:
        return _apply_stops(result, latest, late_stops)
    if result["decision"] == LIMITED and (
        read_problems or not same_json([forms, review, workspace_candidate], [latest, lead, bound])
    ):
        result["decision"] = HOLD
        result["issues"] = ["The evidence changed during verification. Recheck the original files."]
        result.pop("basisSha256", None)
    return result


def _check(args):
    result = _evaluate(args)
    if result["decision"] == LIMITED:
        # Recheck the entire set of originals, including any stop entered while evidence was being read.
        current = _evaluate(args)
        if current["decision"] != LIMITED:
            return current
        if not same_json(result, current):
            return {"format": 1, "decision": HOLD, "asOf": current["asOf"],
                    "issues": ["The evidence changed during verification. Recheck the original files."]}
    return result


def main(argv=None):
    parser = Parser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare", help="create a private worksheet for one configuration", allow_abbrev=False)
    check = sub.add_parser("check", help="verify a saved worksheet and supporting evidence", allow_abbrev=False)
    for command in (prepare, check):
        command.add_argument("packet", type=Path)
        command.add_argument("--jobs", type=Path, required=True, help="the six original verification job folders")
        command.add_argument("--apk", type=Path, required=True, help="the exact build used in this rehearsal")
    prepare.add_argument("--app", choices=evidence.APPS, required=True)
    prepare.add_argument("--mode", choices=evidence.MODES, required=True)
    prepare.add_argument("--accessibility", choices=evidence.ACCESSIBILITY, required=True)
    prepare.add_argument("--model", choices=evidence.MODELS, required=True)
    check.add_argument("--observations", type=Path, action="append", default=[],
                       help="saved worksheet, repeat oldest first; the last supplies the current counts")
    check.add_argument("--workspace", type=Path, help="private built-in practice workspace to check for a recorded stop")
    check.add_argument("--evidence", type=Path, help="private evidence directory")
    check.add_argument("--decision", type=Path, help="completed lead decision for this exact evidence")
    check.add_argument("--signed-record", type=Path, help="private signed decision record to compare by hash")
    check.add_argument("--review-template", type=Path, help="write a new lead decision template")
    check.add_argument("--report", type=Path, help="new file for the sanitized decision and counts")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            _prepare(args)
            return 0
        result = _check(args)
        try:
            if args.review_template and result["decision"] != STOP and "basisSha256" in result:
                _write(args.review_template, decision_template(result["basisSha256"]))
            if args.report:
                _write(args.report, result)
            else:
                print(json.dumps(result, indent=2))
        except OSError:
            print("Cannot write this output. Choose a new path. Existing files are preserved.", file=sys.stderr)
            if result["decision"] == STOP:
                print(json.dumps({"decision": STOP, "issues": result["issues"]}))
                return 2
            return 1
        return {LIMITED: 0, HOLD: 1, STOP: 2}[result["decision"]]
    except evidence.BAD_EVIDENCE:
        print("Unable to verify the candidate or create a new private output. Existing files are preserved.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
