"""Adult observation records must retain unknowns, failures and the actual interval between visits."""

from copy import deepcopy
from datetime import UTC, date, datetime, timedelta

import pytest

from scripts.pilot_observations import (
    COUNTS,
    STOP_CATEGORIES,
    assess,
    stop_reasons,
    template,
)

AS_OF = date(2025, 4, 4)
START = "2025-04-01T09:00:00Z"
RETURN = "2025-04-04T09:00:00Z"


@pytest.fixture
def completed():
    rows = template()
    for row in rows:
        row.update(observedAt=START, stopCategories=[])
        row["checks"] = dict.fromkeys(row["checks"], True)
        row["counts"] = dict.fromkeys(COUNTS, 0) | {"attempts": 1, "completedUnaided": 1}
    rows[-1]["observedAt"] = RETURN
    return rows


def test_template_contains_five_independent_blank_visits_and_zero_observations():
    rows = template()
    assert [row["visit"] for row in rows] == ["firstLesson", "stopAndRecover", "familyReview", "privacyAndHandoff", "returnVisit"]
    assert all(row["observedAt"] is None and row["stopCategories"] is None for row in rows)
    assert all(set(row["counts"].values()) == set(row["checks"].values()) == {None} for row in rows)
    report = assess(rows, AS_OF)
    assert report["status"] == "incomplete" and report["issues"]
    assert report["totals"] == dict.fromkeys(COUNTS)
    assert report["measuredVisits"] == dict.fromkeys(COUNTS, 0)
    rows[0]["counts"]["attempts"] = 2
    assert rows[1]["counts"]["attempts"] is None and template()[0]["counts"]["attempts"] is None


def test_sums_only_observed_counts_and_reports_the_denominator(completed):
    rows = template()
    rows[0] = completed[0]
    rows[0]["counts"].update(attempts=2, completedWithHelp=1, interventions=3, corrections=4, misunderstoodReports=2)
    rows[1]["counts"]["corrections"] = 0
    report = assess(rows, AS_OF)
    assert report["status"] == "incomplete"
    assert report["totals"] == rows[0]["counts"]
    assert report["measuredVisits"] == dict.fromkeys(COUNTS, 1) | {"corrections": 2}
    assert rows[1]["observedAt"] is None and rows[2]["counts"]["corrections"] is None


def test_complete_visits_keep_initial_uncertainty_and_actual_delivery_outcomes(completed):
    completed[0]["checks"].update(modelInputsUnderstoodBefore=False, cameraDestinationUnderstoodBefore=False,
                                  speechCompleted=False, replyDisplayed=True)
    completed[1]["counts"].update(completedUnaided=0, completedWithHelp=1, interventions=2)
    copy = deepcopy(completed)
    result = assess(completed, AS_OF)
    assert result == {"status": "complete", "issues": [], "totals": dict.fromkeys(COUNTS, 0)
                      | {"attempts": 5, "completedUnaided": 4, "completedWithHelp": 1, "interventions": 2},
                      "measuredVisits": dict.fromkeys(COUNTS, 5)}
    assert completed == copy


@pytest.mark.parametrize("change", ["missing time", "missing count", "missing check", "missing categories",
                                    "misunderstanding after notice", "unresolved saves", "no attempts", "all attempts failed"])
def test_incomplete_visit_remains_open_even_if_other_visits_are_complete(completed, change):
    first = completed[0]
    if change == "missing time":
        first["observedAt"] = None
    elif change == "missing count":
        first["counts"]["interventions"] = None
    elif change == "missing check":
        first["checks"]["modelInputsUnderstoodBefore"] = None
    elif change == "missing categories":
        first["stopCategories"] = None
    elif change == "misunderstanding after notice":
        first["checks"]["modelInputsUnderstoodAfter"] = False
    elif change == "unresolved saves":
        first["counts"]["unresolvedSaves"] = 1
    elif change == "no attempts":
        first["counts"] = dict.fromkeys(COUNTS, 0)
    else:
        first["counts"]["completedUnaided"] = 0
    assert assess(completed, AS_OF)["status"] == "incomplete"


@pytest.mark.parametrize("category", STOP_CATEGORIES)
def test_single_stop_counts_even_when_remaining_observations_are_blank(category):
    rows = template()
    rows[1]["stopCategories"] = [category]
    result = assess(rows, AS_OF)
    assert result["status"] == "stop" and STOP_CATEGORIES[category] in result["issues"]
    assert result["totals"]["stops"] is None
    assert "Record the observed stop count for the interruption." in result["issues"]


def test_a_measured_stop_without_a_category_or_even_a_date_remains_a_stop():
    rows = template()
    rows[2]["counts"]["stops"] = 1
    summary = assess(rows, AS_OF)
    assert summary["status"] == "stop" and summary["totals"]["stops"] == 1
    assert summary["measuredVisits"]["stops"] == 1
    assert "Record the stop category for the family review." in summary["issues"]


@pytest.mark.parametrize(("row", "check", "category"), [
    (1, "captureStopped", "unintendedCapture"), (1, "captureStayedOff", "unintendedCapture"),
    (3, "closedRecordHidden", "privateContent"), (3, "onlyCurrentLearnerActionsAvailable", "crossLearnerAction"),
    (3, "originalLocalWorkRetained", "lostRecords"),
])
def test_critical_observation_overrides_a_zero_stop_count_and_reported_success(completed, row, check, category):
    completed[row]["checks"][check] = False
    result = assess(completed, AS_OF)
    assert result["status"] == "stop" and result["totals"]["stops"] == 0
    assert STOP_CATEGORIES[category] in result["issues"]


@pytest.mark.parametrize("damage", ["wrong visit", "missing row", "extra private field", "future", "counts inconsistent",
                                     "category instead of array", "duplicate category", "unknown category beside valid one"])
def test_recognized_stop_remains_visible_even_if_the_worksheet_is_damaged(completed, damage):
    stopped = completed[1]
    stopped["stopCategories"] = ["privateContent"]
    if damage == "wrong visit":
        stopped["visit"] = "private-identifier"
    elif damage == "missing row":
        del completed[0]
    elif damage == "extra private field":
        stopped["private-identifier"] = "private-value"
    elif damage == "future":
        completed[0]["observedAt"] = "2099-01-01T10:00:00Z"
    elif damage == "counts inconsistent":
        stopped["counts"].update(attempts=0, completedWithHelp=4)
    elif damage == "category instead of array":
        stopped["stopCategories"] = "privateContent"
    elif damage == "duplicate category":
        stopped["stopCategories"].append("privateContent")
    else:
        stopped["stopCategories"].append("private-identifier")
    result = assess(completed, AS_OF)
    assert result["status"] == "stop" and STOP_CATEGORIES["privateContent"] in result["issues"]
    assert "private-identifier" not in str(result) and "private-value" not in str(result)
    assert all(count is None for count in result["totals"].values())


@pytest.mark.parametrize("value", [None, True, "private-word", [], [False], {"unrelated": {"stops": 5}},
                                   [{"checks": {"captureStopped": 0}}], [{"counts": {"stops": True}}]])
def test_stop_scan_only_accepts_recognizable_evidence(value):
    assert stop_reasons(value) == []


def test_partial_raw_rows_expose_stops_without_echoing_notes():
    assert stop_reasons({"checks": {"captureStayedOff": False}, "private-key": "private-value"}) == [
        STOP_CATEGORIES["unintendedCapture"]]
    assert stop_reasons([None, {}, {"stopCategories": ["missedSupport", "private-identifier"]}]) == [
        STOP_CATEGORIES["missedSupport"]]


@pytest.mark.parametrize(("field", "value"), [
    ("attempts", True), ("completedUnaided", 0.0), ("stops", -1), ("misunderstoodReports", "0"),
    ("corrections", []), ("interventions", "private-value"), ("completedUnaided", 2),
])
def test_invalid_counts_are_rejected_without_leaking_values(completed, field, value):
    completed[0]["counts"][field] = value
    with pytest.raises(ValueError) as error:
        assess(completed, AS_OF)
    assert "private-value" not in str(error.value)


@pytest.mark.parametrize("damage", ["help without intervention", "nonzero with zero attempts", "missing visit",
                                    "duplicate visit", "out of order", "invalid check type", "extra check",
                                    "extra visit field", "extra count", "unknown category", "wrong category type"])
def test_invalid_or_ambiguous_worksheet_fails_closed(completed, damage):
    first = completed[0]
    if damage == "help without intervention":
        first["counts"].update(completedUnaided=0, completedWithHelp=1)
    elif damage == "nonzero with zero attempts":
        first["counts"].update(attempts=0, completedUnaided=0, unresolvedSaves=2)
    elif damage == "missing visit":
        completed.pop()
    elif damage == "duplicate visit":
        completed[-1] = first.copy()
    elif damage == "out of order":
        completed.reverse()
    elif damage == "invalid check type":
        first["checks"]["modelInputsUnderstoodBefore"] = 1
    elif damage == "extra check":
        first["checks"]["private-identifier"] = True
    elif damage == "extra visit field":
        first["private-identifier"] = "private-value"
    elif damage == "extra count":
        first["counts"]["private-identifier"] = 1
    elif damage == "unknown category":
        first["stopCategories"] = ["private-identifier"]
    else:
        first["stopCategories"] = {}
    with pytest.raises(ValueError) as error:
        assess(completed, AS_OF)
    assert "private-identifier" not in str(error.value) and "private-value" not in str(error.value)


@pytest.mark.parametrize("when", ["", "2025-01-01", "2025-04-01T06:00:00", "2025-02-30T10:00:00Z", 123, True,
                                  "2025-04-01T00:00:00+03:60", "2025-04-05T00:00:00Z", "private-time",
                                  "0001-01-01T00:00:00+12:00", "9999-12-31T23:59:59-12:00"])
def test_invalid_or_future_observation_times_are_rejected(completed, when):
    completed[1]["observedAt"] = when
    with pytest.raises(ValueError) as error:
        assess(completed, AS_OF)
    assert "private-time" not in str(error.value)


def test_cannot_advance_as_of_date_to_accept_a_visit_in_the_future(completed):
    tomorrow = datetime.now(UTC) + timedelta(days=1)
    completed[-1]["observedAt"] = tomorrow.isoformat()
    with pytest.raises(ValueError, match="in the future"):
        assess(completed, tomorrow.date())


def test_a_three_day_calendar_difference_can_be_less_than_72_hours(completed):
    completed[0]["observedAt"] = "2025-03-08T08:00:00-05:00"
    completed[-1]["observedAt"] = "2025-03-11T08:00:00-04:00"
    with pytest.raises(ValueError, match="at least 72 hours"):
        assess(completed, AS_OF)
    completed[-1]["observedAt"] = "2025-03-11T09:00:00-04:00"
    assert assess(completed, AS_OF)["status"] == "complete"


def test_cannot_use_a_return_or_intermediate_observation_before_the_first_lesson(completed):
    completed[2]["observedAt"] = "2025-04-01T08:59:59Z"
    with pytest.raises(ValueError, match="precedes the first lesson"):
        assess(completed, AS_OF)


def test_moving_an_assessment_date_does_not_fill_a_missing_return_visit(completed):
    completed[-1] = template()[-1]
    result = assess(completed, date(2025, 8, 30))
    assert result["status"] == "incomplete" and completed[-1]["observedAt"] is None
    assert result["totals"]["attempts"] == 4 and result["measuredVisits"]["attempts"] == 4


def test_assessment_date_has_an_explicit_type(completed):
    with pytest.raises(ValueError):
        assess(completed, datetime.now(UTC))


def test_prompted_attempt_cannot_be_claimed_as_unaided(completed):
    completed[2]["counts"]["interventions"] = 1
    with pytest.raises(ValueError, match="cannot count as unaided"):
        assess(completed, AS_OF)
    completed[2]["counts"]["attempts"] = 2
    assert assess(completed, AS_OF)["status"] == "complete"


def test_reported_feedback_with_neither_delivery_route_requires_review(completed):
    completed[0]["checks"].update(replyDisplayed=False, speechCompleted=False)
    assert assess(completed, AS_OF)["status"] == "incomplete"


def test_bad_assessment_date_cannot_suppress_a_known_stop():
    rows = template()
    rows[4]["stopCategories"] = ["lostRecords"]
    result = assess(rows, None)
    assert result["status"] == "stop" and "Supply an assessment date." in result["issues"]
