"""Check the learner's navigation through the same public turns as the live lesson."""
import pytest

from src.ai.catalog import CHECKS
from src.ai.fraction_lesson import FractionLesson
from src.ai.worksheet import EXAMPLES


def old_gap():
    return {"item": 0, "started": 1, "result": "revisit", "reasoningStatus": "misconception"}


@pytest.mark.parametrize("explicit_switch", [False, True])
@pytest.mark.parametrize("command,earlier", [
    ("Check what I remember!", False), ("My turn", False), ("Review earlier practice", True),
])
def test_the_confirmation_command_selects_the_same_activity_on_a_new_or_first_page(explicit_switch, command, earlier):
    lesson = FractionLesson([old_gap()])
    if explicit_switch:
        lesson.turn("Read my new worksheet")
    lesson.page_reply("3x+2=17")
    response = lesson.turn(command)
    if earlier:
        assert response["guided"] and "3/4 = ?/8" in response["speech"][0]
    else:
        check = response["check"]
        assert check is not None and CHECKS[check["item"]]["skill"] == "two_step"
        assert CHECKS[check["item"]]["display"].replace(" ", "") != "3x+2=17"
        lesson.turn("end the check")
        assert "3/4 = ?/8" in lesson.turn("review earlier practice")["speech"][0]


@pytest.mark.parametrize("phase", ["attempt", "reason", "clarify"])
@pytest.mark.parametrize("command", ["use the example", "ratio example", "show the bar", "independent practice"])
def test_navigation_during_an_independent_check_preserves_the_answer_and_clarification(phase, command):
    lesson = FractionLesson()
    lesson.turn("my turn")
    if phase != "attempt":
        lesson.turn("six")
    if phase == "clarify":
        lesson.turn("I moved it")
    before = (lesson.phase, lesson.item, lesson.result, lesson.prior, lesson.offered)
    response = lesson.turn(command)
    assert response["check"] is None
    assert (lesson.phase, lesson.item, lesson.result, lesson.prior, lesson.offered) == before
    if phase == "attempt":
        lesson.turn("six")
    assert lesson.turn("I doubled both numbers")["check"]["reasoningStatus"] == "valid"


@pytest.mark.parametrize("history", [[], [old_gap()]])
def test_rejecting_a_readback_discards_the_unconfirmed_expression_and_preserves_prior_work(history):
    lesson = FractionLesson(history)
    lesson.page_reply("3x+2=17")
    read_version = lesson.problem_version
    assert lesson.turn("No, that's not my question.")["check"] is None
    assert lesson.phase == "page" and lesson.problem_version > read_version
    if history:
        response = lesson.turn("review earlier practice")
        assert response["guided"] and "3/4 = ?/8" in response["speech"][0]
    else:
        check = lesson.turn("my turn")["check"]
        assert CHECKS[check["item"]]["skill"] == "fractions"
        lesson.turn("end the check")
        assert lesson.page == EXAMPLES["fractions"]
        assert "3x+2=17" not in lesson.turn("explain again")["speech"][0]
