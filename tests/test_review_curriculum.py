"""Exercise the curriculum comparison with fictional engineering labels."""

import json
from itertools import combinations

import pytest

from scripts import review_curriculum as review
from src.ai.catalog import CHECKS


@pytest.fixture
def completed():
    form = review.template()
    form["reviewer"] = "synthetic-test-team"
    for row in form["questions"]:
        row["answer"] = review.ANSWERS[row["item"]]
    for row in form["pairs"]:
        row["relationship"] = "different" if (row["first"], row["second"]) in review.DIFFERENT_FORMS else "parallel"
    return form


def test_blind_packet_contains_every_current_and_proposed_pair_in_the_same_skill():
    form = review.template()
    assert all(set(q) == {"item", "question", "display", "answer"} and q["answer"] is None for q in form["questions"])
    assert [q["item"] for q in form["questions"]] == list(range(17))
    assert [q["display"] for q in form["questions"][:15]] == [q["display"] for q in CHECKS]
    assert all(set(p) == {"first", "second", "relationship"} and p["relationship"] is None for p in form["pairs"])
    groups = [(0, 1, 2, 3, 4), (5, 6, 7), (8, 9, 10), (11, 12, 15), (13, 14, 16)]
    assert [(p["first"], p["second"]) for p in form["pairs"]] == sorted(p for g in groups for p in combinations(g, 2))
    assert form["reviewer"] == "" and len(form["candidateSha256"]) == 64


def test_engineering_regression_and_synthetic_comparison_report_distinct_provenance(completed):
    engineering = review.baseline()
    comparison = review.compare(completed)
    assert engineering["status"] == "engineering examples agree"
    assert "reviewSha256" not in engineering
    assert comparison["status"] == "reviewed cases agree"
    assert engineering["candidateSha256"] == comparison["candidateSha256"] == completed["candidateSha256"]
    assert comparison["reviewSha256"] == review.fingerprint(completed)
    assert completed["reviewer"] not in json.dumps(comparison)
    for group, count in (("questions", 17), ("pairs", 22)):
        assert engineering[group] == comparison[group] == {"agree": count, "cases": count, "differences": []}
    assert [q["id"] for q in CHECKS] == list(range(15))


def test_disagreements_identify_exercises_and_response_without_reviewer_metadata(completed, tmp_path, capsys):
    completed["questions"][0]["answer"] = 7
    completed["questions"][15]["answer"] = "revise"
    pair = next(p for p in completed["pairs"] if (p["first"], p["second"]) == (12, 15))
    pair["relationship"] = "parallel"
    completed["pairs"][0]["relationship"] = "revise"
    path = tmp_path / "worksheet.json"
    path.write_text(json.dumps(completed))
    assert review.main(["compare", str(path)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "blocked" and "reason" not in result
    assert result["questions"]["differences"] == [
        {"item": 0, "reviewed": 7, "catalogAnswer": 6, "scorerAccepted": False},
        {"item": 15, "reviewed": "revise", "catalogAnswer": 21, "scorerAccepted": False},
    ]
    assert result["pairs"]["differences"] == [
        {**completed["pairs"][0], "firstToSecond": "parallel", "secondToFirst": "parallel"},
        {**pair, "firstToSecond": "different", "secondToFirst": "different"},
    ]


def test_rejects_a_scorer_disagreement_or_one_direction_only_classification(monkeypatch):
    score, transfer = review.score_answer, review.is_transfer
    monkeypatch.setattr(review, "score_answer", lambda text, item: False if item["id"] == 2 else score(text, item))
    monkeypatch.setattr(review, "is_transfer", lambda a, b: (a["id"], b["id"]) != (15, 11) and transfer(a, b))
    result = review.baseline()
    assert result["status"] == "blocked"
    assert result["questions"]["differences"] == [{"item": 2, "reviewed": 4, "catalogAnswer": 4, "scorerAccepted": False}]
    assert result["pairs"]["differences"] == [
        {"first": 11, "second": 15, "relationship": "different", "firstToSecond": "different", "secondToFirst": "parallel"}
    ]


@pytest.mark.parametrize("change", [
    lambda r: r.update(reviewer=" "),
    lambda r: r.update(version=True),
    lambda r: r.update(candidateSha256="0" * 64),
    lambda r: r.update(unrequested="extra"),
    lambda r: r["questions"][0].update(question="different wording"),
    lambda r: r["questions"][0].update(display="different expression"),
    lambda r: r["questions"][0].update(answer=None),
    lambda r: r["questions"][0].update(answer=True),
    lambda r: r["questions"][0].update(item=False),
    lambda r: r["questions"].pop(),
    lambda r: r["pairs"].reverse(),
    lambda r: r["pairs"].pop(),
    lambda r: r["pairs"][0].update(second=1.0),
    lambda r: r["pairs"][1].update(r["pairs"][0]),
    lambda r: r["pairs"][0].update(relationship=""),
])
def test_stale_incomplete_or_edited_worksheets_cannot_pass(completed, change):
    change(completed)
    with pytest.raises(review.ReviewError):
        review.compare(completed)


def test_unreadable_or_duplicate_json_fields_cannot_pass(tmp_path, capsys):
    path = tmp_path / "private-marker"
    for data in [None, b"[]", b"{", b'{"reviewer":"private-marker","reviewer":"duplicate"}']:
        if data is not None:
            path.write_bytes(data)
        assert review.main(["compare", str(path)]) == 1
        result = capsys.readouterr()
        assert "private-marker" not in result.out + result.err
        assert json.loads(result.out)["status"] == "blocked"


def test_reviewer_must_be_unicode_and_length_rule_is_preserved(completed):
    completed["reviewer"] = "x" * 101
    assert review.compare(completed)["status"] == "reviewed cases agree"
    completed["reviewer"] = "private-marker\ud800"
    with pytest.raises(review.ReviewError) as failure:
        review.compare(completed)
    assert "private-marker" not in str(failure.value)


def test_drift_during_comparison_discards_outcomes(completed, monkeypatch):
    digests = iter((completed["candidateSha256"], "changed"))
    monkeypatch.setattr(review, "_identity", lambda: next(digests))
    with pytest.raises(review.ReviewError, match="candidate changed"):
        review.compare(completed)
