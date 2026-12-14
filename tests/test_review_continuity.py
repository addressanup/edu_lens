"""Follow pending practice through the same commands a learner uses to change worksheets."""
import pytest

from src.ai.fraction_lesson import CHECKS, FractionLesson

DAY = 86_400_000


def history(item, days, result="revisit", method=None):
    return {"item": item, "started": (10 - days) * DAY, "result": result, "reasoningStatus": method}


def read(lesson, page):
    assert lesson.turn("read my new page") is None
    lesson.page_reply(page)
    assert lesson.turn("yes")["guided"]


def make_lesson(*attempts, **options):
    return FractionLesson(attempts, clock_ms=lambda: 10 * DAY, **options)


@pytest.mark.parametrize("earlier", [history(0, 4), history(0, 4, "matched", "valid")])
def test_newer_secure_answer_replaces_only_the_pending_review_for_this_skill(earlier):
    lesson = make_lesson(earlier, history(8, 6, "matched", "valid"))
    read(lesson, "1/2=2/4")
    item = lesson.turn("my turn")["check"]["item"]
    lesson.turn(str(CHECKS[item]["answer"]))
    assert lesson.turn("I doubled both")["check"]["reasoningStatus"] == "valid"
    review = lesson.turn("review earlier practice")
    assert review["practice"] == "equations"
    assert review["check"]["elapsedDays"] == 6


def test_switching_pages_keeps_two_gaps_and_a_delayed_check_available():
    lesson = make_lesson(history(0, 5), history(5, 8, "matched", "valid"))
    read(lesson, "x+5=9")
    offered = lesson.turn("my turn")["check"]
    assert offered["item"] == 8
    lesson.turn("4")
    lesson.turn("skip")
    read(lesson, "3x+1=10")

    equation = lesson.turn("review earlier practice")
    assert equation["guided"] and "x + 7 = 11" in equation["speech"][0]
    assert lesson.turn("my turn")["check"]["item"] == 10
    lesson.turn("8")
    assert lesson.turn("I added five to both sides")["check"]["reasoningStatus"] == "valid"
    fraction = lesson.turn("review earlier practice")
    assert fraction["guided"] and "3/4 = ?/8" in fraction["speech"][0]
    followup = lesson.turn("my turn")["check"]["item"]
    lesson.turn(str(CHECKS[followup]["answer"]))
    assert lesson.turn("I doubled both")["check"]["reasoningStatus"] == "valid"
    assert lesson.turn("review earlier practice")["check"]["elapsedDays"] == 8


@pytest.mark.parametrize("clarify", [False, True])
@pytest.mark.parametrize("leave", ["end the check", "read my new page"])
def test_leaving_after_an_answer_preserves_the_answer_for_guided_review(clarify, leave):
    lesson = make_lesson()
    lesson.turn("my turn")
    lesson.turn("6")
    if clarify:
        assert lesson.turn("I moved it")["check"]["reasoningStatus"] == "guessed_or_unclear"
    lesson.turn(leave)
    review = lesson.turn("review earlier practice")
    assert review["guided"] and review["check"] is None and "3/4 = ?/8" in review["speech"][0]
    assert lesson.prior["result"] == "matched" and lesson.offered == 1


@pytest.mark.parametrize("old,first", [
    (history(0, 4), "guided"), (history(0, 4, "matched", "valid"), "retention"),
])
def test_abandoning_a_followup_before_an_answer_keeps_its_original_evidence(old, first):
    lesson = make_lesson(old)
    if first == "guided":
        assert lesson.turn("my turn")["guided"]
    original = lesson.turn("my turn")["check"]
    lesson.turn("end the check")
    followup = lesson.turn("review earlier practice")["check"]
    assert followup is not None and followup["item"] != original["item"]
    assert followup.get("elapsedDays") == original.get("elapsedDays")


def test_selecting_an_older_gap_during_clarification_preserves_both_skills():
    lesson = make_lesson(history(0, 5))
    read(lesson, "x+5=9")
    lesson.turn("my turn")
    lesson.turn("4")
    lesson.turn("I moved it")
    original = lesson.turn("review earlier practice")
    assert original["guided"] and "3/4 = ?/8" in original["speech"][0]
    other = lesson.turn("review earlier practice")
    assert other["guided"] and "x + 7 = 11" in other["speech"][0]


def test_multiple_historical_gaps_respect_device_order_and_pause():
    lesson = make_lesson(history(5, 2), history(0, 2), history(8, 5, "matched", "valid"))
    first = lesson.turn("review earlier practice")
    assert first["guided"] and first["practice"] == "ratios"
    second = lesson.turn("review earlier practice")
    assert second["guided"] and second["practice"] == "equivalent_fractions"
    assert lesson.turn("this is a test")["paused"]
    assert lesson.turn("review earlier practice")["paused"]
    assert lesson.turn("I feel unsafe")["paused"]
    assert lesson.turn("check what I remember")["paused"] and lesson.phase == "support"


@pytest.mark.parametrize("score_version", [1, 2])
@pytest.mark.parametrize("earlier,expected", [
    (history(0, 4, "matched", "valid"), "similar"),
    (history(5, 4, "matched", "valid"), "different"),
    (history(0, 1), "similar"),
    (history(5, 1), "different"),
])
def test_followup_comparison_lasts_for_one_independent_item(score_version, earlier, expected):
    lesson = make_lesson(earlier, score_version=score_version)
    offer = lesson.turn("my turn")
    if offer["guided"]:
        offer = lesson.turn("my turn")
    check = offer["check"]
    assert ("different setting or form" if expected == "different" else "similar form") in offer["speech"][0]
    replies = [check, lesson.turn(str(CHECKS[check["item"]]["answer"]))["check"],
               lesson.turn("I moved it")["check"],
               lesson.turn(f"I multiplied both by {CHECKS[check['item']]['factor']}")["check"]]
    assert replies[-1]["reasoningStatus"] == "valid"
    for reply in replies:
        if score_version == 2:
            assert reply["comparison"] == expected
        else:
            assert "comparison" not in reply
        assert reply.get("elapsedDays") == (4 if earlier["result"] == "matched" else None)
    next_item = lesson.turn("try another")["check"]
    assert next_item["item"] != check["item"]
    assert "comparison" not in next_item and "elapsedDays" not in next_item


def test_each_unexplained_gap_precedes_another_check_on_an_already_reviewed_skill():
    lesson = make_lesson(history(0, 1), history(5, 2), history(8, 3))
    reviews = [lesson.turn("review earlier practice") for _ in range(3)]
    assert all(reply["guided"] and reply["check"] is None for reply in reviews)
    assert [reply["practice"] for reply in reviews] == ["equivalent_fractions", "ratios", "equations"]
