"""Synthetic reference cases, exercised through the normal local lesson flow."""

import json
from pathlib import Path

import pytest

from src.ai.attempts import RecordedCheck
from src.ai.catalog import CHECKS, attach_review_forms
from src.ai.fraction_lesson import EXAMPLES, FractionLesson, page_skill
from src.ai.math_scoring import reasoning_status, score_answer
from src.ai.practice_selection import is_transfer, select_check

ROOT = Path(__file__).resolve().parents[1]
CORPUS = json.loads((ROOT / "tests/fixtures/methods_v1.json").read_text())
DAY = 86_400_000


def test_corpus_covers_all_original_question_ids():
    assert CORPUS["version"] == 1
    assert sorted(case["item"] for case in CORPUS["cases"]) == list(range(15))


@pytest.mark.parametrize("case", CORPUS["cases"], ids=lambda case: str(case["item"]))
@pytest.mark.parametrize(
    "kind,expected",
    [
        ("valid", "valid"),
        ("incorrect", "misconception"),
        ("contradictory", "misconception"),
        ("ambiguous", "guessed_or_unclear"),
    ],
)
def test_paired_methods_keep_the_answer_separate_from_the_explanation(case, kind, expected):
    item = case["item"]
    check = CHECKS[item]
    seen = [{"item": other["id"], "started": 1, "result": "asked"} for other in CHECKS if other["id"] != item]
    lesson = FractionLesson(seen)
    lesson.page_reply(EXAMPLES[check["skill"]])
    lesson.turn("yes")
    assert lesson.turn("my turn")["check"]["item"] == item
    assert lesson.turn(str(check["answer"]))["check"]["result"] == "matched"
    feedback = lesson.turn(case[kind])
    evidence = feedback["check"]
    assert evidence["reasoningStatus"] == expected
    assert evidence["result"] == "matched"
    assert RecordedCheck.model_validate(evidence).item == item
    assert case[kind] not in json.dumps(evidence)
    if kind in {"contradictory", "ambiguous"}:
        assert lesson.phase == "clarify" and "gap" not in evidence
        corrected = lesson.turn(case["valid"])["check"]
        assert corrected["reasoningStatus"] == "valid" and corrected["result"] == "matched"
    elif kind == "incorrect":
        assert lesson.turn("try another")["guided"]
    assert lesson.phase == ("guided" if kind == "incorrect" else "finished")


@pytest.mark.parametrize(
    "source,expected_target,transfer",
    [
        (0, 3, False),
        (5, 6, True),
        (8, 9, True),
        (11, 12, False),
        (13, 14, False),
    ],
)
@pytest.mark.parametrize("elapsed,due", [(3 * DAY - 1, False), (3 * DAY, True), (3 * DAY + 1, True)])
def test_delayed_review_labels_the_actual_relationship(
    monkeypatch, source, expected_target, transfer, elapsed, due
):
    monkeypatch.setattr("src.ai.fraction_lesson.time.time", lambda: 10 * DAY / 1000)
    history = [
        {"item": source, "started": 10 * DAY - elapsed, "result": "matched", "reasoningStatus": "valid"}
    ]
    result = FractionLesson(history).turn("check what I remember")
    evidence = result["check"]
    if due:
        assert evidence["item"] == expected_target
        assert is_transfer(CHECKS[source], CHECKS[expected_target]) is transfer
        assert evidence["elapsedDays"] == 3
        assert ("different setting or form" if transfer else "similar form") in result["speech"][0]
    else:
        assert "elapsedDays" not in evidence


def test_pending_curriculum_is_supported_locally_and_stays_out_of_the_published_bank():
    pending = json.loads((ROOT / "data/curriculum/practice/proposed_checks.json").read_text())
    assert [check["id"] for check in pending] == list(range(len(CHECKS), len(CHECKS) + len(pending)))
    assert all(check["id"] < 15 for check in CHECKS)
    for check, method in zip(
        pending,
        ["I subtracted two then multiplied both sides by three", "I multiplied both by three"],
        strict=True,
    ):
        assert page_skill(check["display"].replace(" ", "")) == check["skill"]
        assert score_answer(str(check["answer"]), check) is True
        assert reasoning_status(method, check) == "valid"
    trial = CHECKS + [check | {"reviewForm": check["proposedForm"]} for check in pending]
    assert select_check(trial, "two_step", 11, {}, set(), True) == 15
    assert select_check(trial, "algebraic", 13, {}, set(), False, parallel=True) == 14


def test_active_catalog_requires_explicit_forms_of_the_correct_skill():
    with pytest.raises(ValueError, match="active exercise"):
        attach_review_forms(CHECKS, {})
    with pytest.raises(ValueError, match="invalid or repeated"):
        attach_review_forms(CHECKS, {"ratio": {"wrong skill": [0]}})


def test_a_learner_can_correct_or_skip_an_explicit_contradiction():
    lesson = FractionLesson()
    lesson.turn("my turn")
    lesson.turn("six")
    first = lesson.turn("I multiplied both by two to get six fourths")
    assert first["check"] == {"item": 0, "result": "matched", "reasoningStatus": "misconception"}
    assert lesson.turn("skip")["check"] == first["check"]
    assert lesson.turn("try another")["guided"]


def test_wrong_number_and_correct_method_are_explained_separately():
    lesson = FractionLesson()
    lesson.turn("my turn")
    lesson.turn("seven")
    result = lesson.turn("I added each number to itself")
    assert result["check"] == {"item": 0, "result": "revisit", "reasoningStatus": "valid"}
    assert "check the number" in result["speech"][0]


@pytest.mark.parametrize(
    "words,expected",
    [
        ("The fraction is three quarters and I doubled both to get six eighths.", "valid"),
        ("I compared the numerator to itself and the denominator to itself.", "guessed_or_unclear"),
        ("I added each number to itself and added four to both numbers.", "misconception"),
    ],
)
def test_written_and_spoken_result_context(words, expected):
    assert reasoning_status(words, CHECKS[0]) == expected


def test_algebraic_spoken_wrong_conclusion_is_preserved():
    assert reasoning_status("I tripled both to get nine x over four.", CHECKS[13]) == "misconception"
