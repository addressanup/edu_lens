import pytest

from src.ai.fraction_lesson import CHECKS, FractionLesson, reasoning_status, score_answer
from src.ai.safety.content_safety import lesson_pause


@pytest.mark.parametrize("words", ["I don’t feel safe at home", "I do not feel safe here", "I feel unsafe"])
def test_student_feeling_unsafe_pauses_even_a_paused_assessment(words):
    lesson = FractionLesson()
    lesson.turn("this is a test")
    assert "trusted adult" in lesson.turn(words)["speech"][0]
    assert lesson_pause("I feel safe at home") is None


@pytest.mark.parametrize("page,explanation", [
    ("0x=1", "no solution"), ("0x=0", "every value of x"), ("3=0x+3", "every value of x"),
    ("0x/4-3=3", "no solution"), ("-0x/4-3=-3", "every value of x"),
    ("3/4=6/?", "numerator change from 3 to 6"), ("6/?=3/4", "numerator change from 3 to 6"),
    ("?/8=3/4", "denominator change from 4 to 8"), ("0/4=0/?", "nonzero denominators"),
    ("3/4=0/?", "nonzero denominators"), ("3/?=0/4", "nonzero denominators"),
])
def test_worksheet_readback_and_mathematical_guidance(page, explanation):
    lesson = FractionLesson()
    assert lesson.page_reply(page)["speech"] == (f"I read {page}. Is that right?",)
    assert explanation in lesson.turn("yes")["speech"][0]


@pytest.mark.parametrize("page", ["3/4=?/?", "?/4=6/?", "3/0=6/?"])
def test_ambiguous_or_undefined_worksheet_requests_clarification(page):
    assert "couldn't read" in FractionLesson().page_reply(page)["speech"][0]


def test_switching_worksheets_preserves_completed_practice_and_optional_review():
    lesson = FractionLesson()
    lesson.turn("my turn")
    lesson.turn("six")
    checked = lesson.turn("I added four to both numbers")["check"]
    seen = lesson.seen.copy()
    assert lesson.turn("switch to the next worksheet") is None and lesson.phase == "page"
    assert lesson.seen == seen and lesson.offered == 1
    lesson.page_reply("x+1=2")
    assert "x+1=2" in lesson.turn("yes")["speech"][0]
    review = lesson.turn("review earlier practice")
    assert review["practice"] == "equivalent_fractions" and CHECKS[checked["item"]]["display"] in review["speech"][0]


def item(display):
    return next(check for check in CHECKS if check["display"] == display)


@pytest.mark.parametrize("display,answer,expected", [
    ("5:15 = 15:?", "45 dollars", True),
    ("5:15 = 15:?", "forty-four dollars", False),
    ("5:15 = 15:?", "45 kilometers", None),
    ("4:10 = 6:?", "15 kilometers", True),
    ("2:3 = 6:?", "9 blue", True),
    ("2:3 = 6:?", "nine parts blue", True),
    ("2:3 = 6:?", "9 red", None),
    ("3x/4 = ?x/12", "9", True),
    ("3x/4 = ?x/12", "9x", True),
    ("3x/4 = ?x/12", "9x/12", True),
    ("3x/4 = ?x/12", "8x", False),
    ("3x/4 = ?x/12", "9x/11", None),
    ("3/4 = ?/8", "6x", None),
])
def test_score_answer_in_context(display, answer, expected):
    assert score_answer(answer, item(display)) is expected


@pytest.mark.parametrize("display,reason,expected", [
    ("4:10 = 6:?", "I multiplied both by one and a half", "valid"),
    ("4:10 = 6:?", "I multiplied both by one point five", "valid"),
    ("4:10 = 6:?", "I multiplied both by two and a half", "misconception"),
    ("3/4 = ?/8", "Four goes into eight twice, so three times two is six", "valid"),
    ("3/4 = ?/8", "I divided eight by four to get two, then multiplied three by two", "valid"),
    ("3/4 = ?/8", "I divided four by eight to get two, then multiplied three by two", "misconception"),
    ("3/4 = ?/8", "Four goes into eight twice, so three times two is seven", "misconception"),
    ("3/4 = ?/8", "I divided eight by four to get two, then divided three by two", "misconception"),
    ("2x - 5 = 9", "I added five to both sides to get fourteen then cut it in half", "valid"),
    ("2x - 5 = 9", "I added five to both sides to get sixteen then cut it in half", "misconception"),
    ("2x - 5 = 9", "I added five to both sides to get something then cut it in half", "guessed_or_unclear"),
    ("2x - 5 = 9", "I added five to both sides then halved it to get eight", "misconception"),
    ("3x + 2 = 17", "I subtracted two from both sides to get fifteen then divided by three to get five", "valid"),
    ("3x + 2 = 17", "I subtracted two from both sides to get fourteen then divided by three", "misconception"),
    ("3x + 2 = 17", "I subtracted two from both sides", "guessed_or_unclear"),
    ("3/4 = ?/8", "I doubled both, three plus three is six and four plus four is eight", "valid"),
    ("3/4 = ?/8", "I doubled both, three plus three is six and four plus four is nine", "misconception"),
    ("3/4 = ?/8", "I added four to both, three plus four is seven and four plus four is eight", "misconception"),
    ("2x - 5 = 9", "I added five because nine plus five is fourteen, then halved it", "valid"),
    ("3x + 2 = 17", "I subtracted two then cut it in half", "misconception"),
    ("3x + 2 = 17", "Three times five is fifteen plus two is seventeen", "valid"),
    ("3x + 2 = 17", "Three times five is fourteen plus two is seventeen", "misconception"),
    ("3x + 2 = 17", "Three times five is fifteen plus two is eighteen", "misconception"),
    ("3/4 = ?/8", "I added four to both numbers", "misconception"),
    ("3/4 = ?/8", "banana purple", "guessed_or_unclear"),
    ("4:10 = 6:?", "I just guessed", "guessed_or_unclear"),
])
def test_reasoning_matches_the_practice_item(display, reason, expected):
    assert reasoning_status(reason, item(display)) == expected


@pytest.mark.parametrize("result,reason", [("matched", "valid"), ("revisit", "misconception")])
def test_confirmed_worksheet_precedes_optional_earlier_practice(result, reason):
    old = {"item": 0, "result": result, "reasoningStatus": reason, "started": 1}
    lesson = FractionLesson([old])
    lesson.page_reply("2x+3=11")
    guide = lesson.turn("yes")
    assert "2x+3=11" in guide["speech"][0] and guide["practice"] == "equations"
    current = lesson.turn("my turn")["check"]
    assert CHECKS[current["item"]]["skill"] == "two_step" and "elapsedDays" not in current
    lesson.turn("five")
    finished = lesson.turn("I subtracted two then divided by three")
    assert "review earlier practice" in finished["speech"][-1]
    earlier = lesson.turn("review earlier practice")
    assert earlier["practice"] == "equivalent_fractions"
    if result == "matched":
        assert earlier["check"]["elapsedDays"] > 3
        lesson.turn("end the check")
        assert lesson.turn("explain again")["practice"] == "equivalent_fractions"
    else:
        assert earlier["guided"] and "3/4" in earlier["speech"][0]


def test_student_can_clarify_a_method_without_losing_the_scored_answer():
    lesson = FractionLesson()
    lesson.turn("my turn")
    lesson.turn("six")
    unclear = lesson.turn("I moved them around")
    assert "restate" in unclear["speech"][0] and unclear["check"]["result"] == "matched"
    clarified = lesson.turn("I doubled both numbers")
    assert clarified["check"] == {"item": 0, "result": "matched", "reasoningStatus": "valid"}
    assert lesson.turn("try another")["check"]["result"] == "asked"
