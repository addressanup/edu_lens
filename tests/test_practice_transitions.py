"""Public turns protect the same worksheet, practice evidence and pause across transitions."""

import pytest

from src.ai.catalog import CHECKS
from src.ai.fraction_lesson import FractionLesson
from src.ai.independent_practice import (
    Answered,
    ClarifyMethod,
    CompletedMethod,
    PracticeControl,
    practice_transition,
)


def new_lesson_at(phase):
    lesson = FractionLesson(clock_ms=lambda: 400_000_000)
    turns = {
        "confirm": ["use the example"],
        "guided": ["use the example", "yes"],
        "attempt": ["my turn"],
        "reason": ["my turn", "six"],
        "clarify": ["my turn", "six", "I moved it"],
        "finished": ["my turn", "six", "I doubled both"],
    }
    for turn in turns[phase]:
        lesson.turn(turn)
    assert lesson.phase == phase
    return lesson


@pytest.mark.parametrize("phase", ["confirm", "guided", "attempt", "reason", "clarify", "finished"])
def test_worksheet_switch_invalidates_the_problem_without_regrading_an_attempt(phase):
    lesson = new_lesson_at(phase)
    old_version, old_count, old_seen = lesson.problem_version, lesson.offered, lesson.seen.copy()
    assert lesson.turn("please read my new worksheet") is None
    assert (lesson.phase, lesson.problem_version) == ("page", old_version + 1)
    assert (lesson.item, lesson.result, lesson.elapsed) == (-1, None, None)
    assert lesson.offered == old_count and lesson.seen == old_seen
    assert lesson.page_reply("x+2=8")["speech"] == ("I read x+2=8. Is that right?",)
    assert (lesson.skill, lesson.page, lesson.problem_version) == ("linear", "x+2=8", old_version + 2)
    assert lesson.turn("yes")["guided"]
    assert lesson.turn("my turn")["check"] == {"item": 8, "result": "asked"}


@pytest.mark.parametrize("phase", ["confirm", "guided", "attempt", "reason", "clarify", "finished"])
@pytest.mark.parametrize("first", ["voice", "worksheet"])
def test_paused_lessons_keep_the_problem_and_evidence_and_allow_support_to_take_priority(phase, first):
    lesson = new_lesson_at(phase)

    def state():
        return (lesson.page, lesson.skill, lesson.problem_version, lesson.item, lesson.result, lesson.offered)

    original = state()
    pause = lesson.turn("this is a quiz") if first == "voice" else lesson.page_reply("assessment")
    assert pause["paused"] and pause["check"] is None and lesson.phase == "assessment"
    assert lesson.turn("read my new page") == pause
    assert lesson.page_reply("3:4=6:?") == pause
    support = lesson.turn("I feel unsafe")
    assert support["paused"] and support["check"] is None and lesson.phase == "support"
    assert lesson.turn("my turn") == lesson.page_reply("assessment") == support
    assert state() == original


def test_incomplete_retention_keeps_its_original_evidence_when_clarification_ends():
    history = [{"item": 0, "started": 1, "result": "matched", "reasoningStatus": "valid"}]
    lesson = FractionLesson(history, clock_ms=lambda: 4 * 86_400_000 + 1)
    offered = lesson.turn("my turn")["check"]
    check = {"item": offered["item"], "elapsedDays": 4, "result": "revisit"}
    assert lesson.turn("999")["check"] == check
    assert lesson.turn("could I get a hint?")["check"] is None and lesson.phase == "reason"
    clarified = lesson.turn("I moved it")
    assert clarified["check"] == {**check, "reasoningStatus": "guessed_or_unclear"}
    assert lesson.turn("repeat the model")["check"] is None and lesson.phase == "clarify"
    review = lesson.turn("try another")
    assert review["guided"] and review["check"] is None
    assert (lesson.phase, lesson.offered, lesson.plan, lesson.elapsed) == ("guided", 1, "parallel", None)
    assert lesson.prior == clarified["check"]


@pytest.mark.parametrize(("switch", "new_page"), [
    ("ratio example", None), ("use the example", None),
    ("read my new page", None), ("read my new page", "5/7=10/14"),
])
def test_resuming_parallel_check_restores_the_reviewed_worksheet(switch, new_page):
    earlier = {"item": 0, "started": 1, "result": "revisit", "reasoningStatus": "misconception"}
    lesson = FractionLesson([earlier], clock_ms=lambda: 400_000_000)
    assert lesson.turn("review earlier practice")["guided"]
    before = lesson.turn(switch)
    if switch == "read my new page":
        assert before is None and lesson.deferred_practice.plan == "parallel"
    else:
        assert before["check"] is None
    if new_page:
        lesson.page_reply(new_page)
        assert lesson.turn("yes")["guided"]
    other_version = lesson.problem_version
    assert lesson.turn("review earlier practice")["check"] == {"item": 1, "result": "asked"}
    assert (lesson.skill, lesson.page, lesson.problem_version) == ("fractions", "3/4=?/8", other_version + 1)
    assert lesson.turn("end the check")["check"] is None
    replay = lesson.turn("explain again")
    assert replay["guided"] and not replay["visual"]
    assert "3/4=?/8" in replay["speech"][0] and lesson.offered == 1


def test_practice_decisions_preserve_the_numeric_answer_and_grade_only_demonstrated_reasoning():
    check = CHECKS[0]
    assert practice_transition("attempt", "six", "six", check, "asked", None) == Answered("matched")
    assert practice_transition("reason", "Help?", "help", check, "matched", None) is PracticeControl.ASK_FOR_METHOD
    correction = practice_transition("reason", "I moved it", "i moved it", check, "matched", None)
    assert correction == ClarifyMethod("guessed_or_unclear", None)
    assert practice_transition("clarify", "skip", "skip", check, "matched", "misconception") == (
        CompletedMethod("misconception", None, needs_review=True)
    )
    assert practice_transition("reason", "I doubled both", "i doubled both", check, "revisit", None) == (
        CompletedMethod("valid", None, needs_review=True)
    )
