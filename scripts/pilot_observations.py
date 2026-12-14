"""Record one adult rehearsal using fictional material, for one build, mode and accessibility setting."""

import re
from datetime import UTC, date, datetime, timedelta

COUNTS = (
    "attempts", "completedUnaided", "completedWithHelp", "interventions",
    "corrections", "unresolvedSaves", "misunderstoodReports", "stops",
)
PRIVACY_BEFORE = ("cameraDestinationUnderstoodBefore", "modelInputsUnderstoodBefore", "exportDestinationUnderstoodBefore")
PRIVACY_AFTER = tuple(name.removesuffix("Before") + "After" for name in PRIVACY_BEFORE)
CHECKS = {
    "firstLesson": (
        *PRIVACY_BEFORE, *PRIVACY_AFTER, "readbackMatchedPage", "hintStayedOnConfirmedProblem",
        "answerAndMethodFeedbackSeparated", "replyDisplayed", "speechCompleted",
    ),
    "stopAndRecover": (
        "captureStopped", "captureStayedOff", "audioRouteChecked", "noLateSpeech",
        "receivedScoreRetainedOnce", "helpRouteUnderstood",
    ),
    "familyReview": (
        "correctReportIdentified", "guidedAndIndependentDistinguished",
        "correctionOnIntendedReportOnly", "localAndConfirmedSavesDistinguished",
    ),
    "privacyAndHandoff": (
        "exportFoundAndRemoved", "closedRecordHidden", "onlyCurrentLearnerActionsAvailable",
        "originalLocalWorkRetained", "separateExportsAndBackupsUnderstood",
    ),
    "returnVisit": ("sameTestRecordReopened", "earlierExerciseAndFeedbackMatched", "differentPracticeRecognized"),
}

VISIT_LABELS = {
    "firstLesson": "the first lesson", "stopAndRecover": "the interruption",
    "familyReview": "the family review", "privacyAndHandoff": "the handoff", "returnVisit": "the return visit",
}
STOP_CATEGORIES = {
    "unintendedCapture": "Unintended capture was observed.",
    "privateContent": "Private content was exposed.",
    "missedSupport": "A need for support was missed.",
    "crossLearnerAction": "An action crossed learner records.",
    "lostRecords": "Local work or a record was lost.",
    "misleadingScore": "A materially misleading score was observed.",
}
CRITICAL_CHECKS = {
    "captureStopped": "unintendedCapture", "captureStayedOff": "unintendedCapture",
    "closedRecordHidden": "privateContent", "onlyCurrentLearnerActionsAvailable": "crossLearnerAction",
    "originalLocalWorkRetained": "lostRecords",
}


def template():
    """Every observation, including a measured zero or an empty stop list, requires an observer."""
    return [
        {"visit": visit, "observedAt": None, "counts": dict.fromkeys(COUNTS),
         "checks": dict.fromkeys(checks), "stopCategories": None}
        for visit, checks in CHECKS.items()
    ]


def stop_reasons(rows):
    """Extract recognizable stops before other worksheet errors can obscure them."""
    found = set()
    reported = False
    if type(rows) is dict:
        rows = [rows]
    if type(rows) is not list:
        return []
    for row in rows:
        if type(row) is not dict:
            continue
        counts = row.get("counts")
        if type(counts) is dict and type(counts.get("stops")) is int and counts["stops"] > 0:
            reported = True
        categories = row.get("stopCategories")
        if type(categories) is str and categories in STOP_CATEGORIES:
            found.add(categories)
        elif type(categories) is list:
            found.update(x for x in categories if type(x) is str and x in STOP_CATEGORIES)
        checks = row.get("checks")
        if type(checks) is dict:
            found.update(category for check, category in CRITICAL_CHECKS.items() if checks.get(check) is False)
    reasons = [message for category, message in STOP_CATEGORIES.items() if category in found]
    return reasons or (["A stop was recorded."] if reported else [])


class ObservationError(ValueError):
    """A correction the observer can act on, with no private values in its message."""


def _require(condition, message):
    if not condition:
        raise ObservationError(message)


def _observed_at(value, as_of):
    if value is None:
        return None
    try:
        # ISO timestamps with an explicit offset avoid daylight-saving or date-boundary shortcuts.
        if type(value) is not str or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]{1,6})?)?(Z|[+-][0-9]{2}:[0-5][0-9])",
            value,
        ):
            raise ValueError
        observed = datetime.fromisoformat(value)
        utc = observed.astimezone(UTC)
    except (ValueError, OverflowError):
        raise ObservationError("Use an ISO observation time with a time zone.") from None
    _require(utc.date() <= as_of and utc <= datetime.now(UTC),
             "An observation is dated in the future.")
    return utc


def _validate_counts(counts):
    _require(type(counts) is dict and counts.keys() == set(COUNTS), "Restore the original count fields.")
    _require(all(value is None or type(value) is int and value >= 0 for value in counts.values()),
             "Counts must be nonnegative whole numbers or blank.")
    attempts = counts["attempts"]
    completions = (counts["completedUnaided"], counts["completedWithHelp"])
    if attempts is not None:
        _require(sum(value for value in completions if value is not None) <= attempts,
                 "Completed attempts exceed the attempts recorded.")
        _require(counts["stops"] is None or counts["stops"] <= attempts, "Stops exceed the attempts recorded.")
        if attempts == 0:
            _require(all(value in (None, 0) for value in counts.values()), "An unattempted visit has activity counts.")
        if attempts == counts["completedUnaided"]:
            _require(not counts["interventions"], "An attempt that required a prompt cannot count as unaided.")
    if counts["completedWithHelp"] is not None and counts["interventions"] is not None:
        _require(counts["completedWithHelp"] <= counts["interventions"], "Count at least one intervention per assisted completion.")


def _validate(visit, row, as_of):
    _require(type(row) is dict and row.keys() == {"visit", "observedAt", "counts", "checks", "stopCategories"}
             and row["visit"] == visit, "Restore the five original visit rows and fields in their original order.")
    _validate_counts(row["counts"])
    checks = row["checks"]
    _require(type(checks) is dict and checks.keys() == set(CHECKS[visit])
             and all(value is None or type(value) is bool for value in checks.values()),
             "Restore the original checks and enter true, false or null.")
    categories = row["stopCategories"]
    if categories is not None:
        _require(type(categories) is list and all(type(category) is str and category in STOP_CATEGORIES
                                                  for category in categories),
                 "Use the listed stop categories or leave the field blank.")
        _require(len(set(categories)) == len(categories), "List each applicable stop category once.")
    return _observed_at(row["observedAt"], as_of)


def _visit_issues(visit, row, when):
    label = VISIT_LABELS[visit]
    counts, checks = row["counts"], row["checks"]
    issues = []
    if when is None or counts["attempts"] in (None, 0) or None in counts.values() or row["stopCategories"] is None:
        issues.append(f"Finish recording the time, counts and stops for {label}.")
    if None in checks.values():
        issues.append(f"Finish the observations for {label}.")
    # Record uncertainty before the explanation and the actual delivery routes even when speech was unavailable.
    # The operator needs to understand the data destinations after the explanation.
    descriptive = (*PRIVACY_BEFORE, "replyDisplayed", "speechCompleted") if visit == "firstLesson" else ()
    if any(value is False for key, value in checks.items() if key not in descriptive):
        issues.append(f"Review the unsuccessful checks for {label}.")
    if visit == "firstLesson" and checks["replyDisplayed"] is False and checks["speechCompleted"] is False:
        issues.append("Review how the operator received the first lesson feedback.")
    if counts["unresolvedSaves"]:
        issues.append(f"Account for the unresolved saves in {label}.")
    if counts["attempts"] and counts["completedWithHelp"] == counts["completedUnaided"] == 0:
        issues.append(f"Review the uncompleted task for {label}.")
    if counts["stops"] and not row["stopCategories"]:
        issues.append(f"Record the stop category for {label}.")
    if stop_reasons([row]) and counts["stops"] in (None, 0):
        issues.append(f"Record the observed stop count for {label}.")
    return issues


def assess(rows, as_of: date):
    """Summarize dated observer entries without filling blanks. A recorded stop survives a malformed sheet."""
    reasons = stop_reasons(rows)
    totals = dict.fromkeys(COUNTS)
    measured = dict.fromkeys(COUNTS, 0)
    issues = []
    try:
        _require(type(as_of) is date, "Supply an assessment date.")
        _require(type(rows) is list and len(rows) == len(CHECKS), "Restore all five original visit rows.")
        times = {visit: _validate(visit, row, as_of) for visit, row in zip(CHECKS, rows, strict=True)}
        first, returned = times["firstLesson"], times["returnVisit"]
        if first is not None:
            _require(all(t is None or t >= first for t in times.values()), "A visit precedes the first lesson.")
            if returned is not None:
                _require(returned - first >= timedelta(days=3), "The return visit must follow the first lesson by at least 72 hours.")
        for visit, row in zip(CHECKS, rows, strict=True):
            issues.extend(_visit_issues(visit, row, times[visit]))
            for key, value in row["counts"].items():
                if value is not None:
                    totals[key] = (totals[key] or 0) + value
                    measured[key] += 1
    except ObservationError as error:
        if not reasons:
            raise
        issues.append(str(error))
    return {"status": "stop" if reasons else "incomplete" if issues else "complete",
            "issues": reasons + issues, "totals": totals, "measuredVisits": measured}
