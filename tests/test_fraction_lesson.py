import pytest

from src.ai.fraction_lesson import (
    CHECKS,
    FractionLesson,
    reasoning_status,
    score_answer,
)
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


@pytest.mark.parametrize("reference", CHECKS, ids=lambda check: check["display"])
def test_independent_question_differs_from_confirmed_worksheet(reference):
    lesson = FractionLesson()
    page = reference["display"].replace(" ", "")
    lesson.page_reply(page)
    lesson.turn("yes")
    next_item = lesson.turn("my turn")["check"]["item"]
    assert CHECKS[next_item]["display"].replace(" ", "") != page


@pytest.mark.parametrize("page", ["3/4=?/8", "?/8=3/4", "6/8=3/4"])
def test_switch_keeps_guided_work_out_of_independent_scoring(page):
    lesson = FractionLesson()
    lesson.page_reply(page)
    lesson.turn("yes")
    version = lesson.problem_version
    lesson.turn("read my new page")
    assert lesson.problem_version > version
    lesson.turn("use the example")
    lesson.turn("yes")
    offered = lesson.turn("my turn")["check"]["item"]
    assert CHECKS[offered]["display"] != "3/4 = ?/8"


def test_no_independent_score_when_two_step_bank_is_exhausted():
    lesson = FractionLesson()
    lesson.page_reply("3x+2=17")
    lesson.turn("yes")
    independent = lesson.turn("my turn")["check"]
    assert CHECKS[independent["item"]]["display"] == "2x - 5 = 9"
    lesson.turn("seven")
    assert lesson.turn("I added five and then halved it")["check"]["reasoningStatus"] == "valid"
    review = lesson.turn("try another")
    assert "review" in review["speech"][0].lower()
    assert review["guided"] and review["check"] is None and lesson.offered == 1
    assert lesson.phase == "guided"
    assert lesson.turn("my turn")["check"] is None
    assert "new page" in lesson.turn("explain again")["speech"][-1]


def test_retired_exercises_are_readable_but_never_offered(monkeypatch):
    monkeypatch.setitem(CHECKS[0], "retired", True)
    lesson = FractionLesson([{"item": 0, "result": "revisit", "started": 1}])
    first = lesson.turn("my turn")["check"]
    assert first["item"] == 1
    assert CHECKS[0]["display"] == "3/4 = ?/8"


@pytest.mark.parametrize("explanation,expected", [
    ("Eleven minus seven is four", "valid"),
    ("I subtracted seven from eleven to get four", "valid"),
    ("I subtracted seven from only the left side", "misconception"),
    ("I subtracted seven from the right side only", "misconception"),
    ("I subtracted seven from eleven to get five", "misconception"),
    ("I looked at only the left side", "guessed_or_unclear"),
    ("I did some subtraction", "guessed_or_unclear"),
    ("Nine minus three is six", "guessed_or_unclear"),
])
def test_independent_equation_method_records_only_demonstrated_evidence(explanation, expected):
    lesson = FractionLesson()
    lesson.page_reply("x+5=9")
    lesson.turn("yes")
    offered = lesson.turn("my turn")["check"]
    assert CHECKS[offered["item"]]["display"] == "x + 7 = 11"
    lesson.turn("four")
    result = lesson.turn(explanation)["check"]
    assert result["reasoningStatus"] == expected
    # "Eleven minus seven is five" is an arithmetic error with the correct inverse.
    assert ("gap" in result) == (expected == "misconception" and "side" in explanation)


def test_two_step_method_can_be_shown_with_numeric_inverse_calculations():
    check = item("3x + 2 = 17")
    assert reasoning_status("Seventeen minus two is fifteen, and fifteen divided by three is five", check) == "valid"


@pytest.mark.parametrize("spoken,expected", [
    ("nine", True), ("nine x over twelve", True), ("9 x / 12", True), ("nine over twelve", None),
])
def test_spoken_coefficient_and_complete_fraction(spoken, expected):
    assert score_answer(spoken, item("3x/4 = ?x/12")) is expected


def test_switching_built_in_examples_resets_the_problem_version():
    lesson = FractionLesson()
    lesson.turn("use the example")
    opening = lesson.problem_version
    lesson.turn("yes")
    lesson.turn("explain again")
    assert lesson.problem_version == opening
    lesson.turn("equation example")
    assert lesson.problem_version > opening


def test_latched_pause_is_exposed_to_the_device():
    lesson = FractionLesson()
    assert lesson.turn("this is a quiz")["paused"]
    assert lesson.turn("I feel unsafe")["paused"]
    assert lesson.turn("read the next page")["paused"]
    assert lesson.phase == "support"


@pytest.mark.parametrize("page,excluded", [("3/4=6/?", 0), ("8/8=1/1", None),
                                           ("?/4=6/8", 0), ("?x/4=9x/12", 13), ("?/4=9x/12", 13),
                                           ("6:9=2:?", 5)])
def test_moving_the_blank_does_not_make_a_worked_proportion_independent(page, excluded):
    lesson = FractionLesson()
    lesson.page_reply(page)
    lesson.turn("yes")
    offered = lesson.turn("my turn")["check"]["item"]
    if excluded is None:
        assert offered == 0
    else:
        assert offered != excluded


@pytest.mark.parametrize("display,words", [
    ("3/4 = ?/8", "I multiplied both by two thirds"),
    ("3/4 = ?/8", "I multiplied both by two over three"),
    ("3/4 = ?/8", "I multiplied both by two and two thirds"),
    ("3/4 = ?/8", "I doubled both and then tripled both"),
    ("3/4 = ?/8", "I multiplied both by two, then by three"),
    ("3/4 = ?/8", "I divided by two and multiplied both by two"),
    ("3/4 = ?/8", "I divided eight by four to get two, multiplied three by two, then tripled both"),
    ("3/4 = ?/8", "I tripled both first, divided eight by four to get two, then multiplied three by two"),
    ("x + 7 = 11", "I subtracted 7/2 from both sides"),
    ("3x = 21", "I divided both sides by 3 / 2"),
    ("x + 7 = 11", "I subtracted seven from both sides to get four eighths"),
    ("x + 7 = 11", "I subtracted seven from eleven, which is five"),
    ("3x + 2 = 17", "I subtracted two from both sides and divided both sides by 3/0"),
])
def test_fractional_or_contradictory_instructions_do_not_earn_evidence(display, words):
    assert reasoning_status(words, item(display)) != "valid"


@pytest.mark.parametrize("display,words", [
    ("3x + 2 = 17", "Three times five plus two is seventeen"),
    ("2x - 5 = 9", "Two times seven minus five is nine"),
    ("4:10 = 6:?", "I multiplied both by three halves"),
])
def test_exact_substitution_and_equivalent_rational_factors_earn_credit(display, words):
    assert reasoning_status(words, item(display)) == "valid"


def test_retired_history_cannot_reopen_a_review_or_score_an_exhausted_bank(monkeypatch):
    for check in CHECKS:
        if check["skill"] == "fractions":
            monkeypatch.setitem(check, "retired", True)
    prior = {"item": 0, "result": "revisit", "reasoningStatus": "misconception", "started": 1}
    lesson = FractionLesson([prior])
    assert "no pending review" in lesson.turn("review earlier practice")["speech"][0]
    assert lesson.turn("my turn")["check"] is None
    assert lesson.offered == 0 and lesson.phase == "guided"
    lesson.turn("read my new page")
    lesson.page_reply("x+3=9")
    lesson.turn("yes")
    offered = lesson.turn("my turn")["check"]["item"]
    assert CHECKS[offered]["skill"] == "linear" and lesson.offered == 1


def test_explicit_review_after_readback_uses_the_saved_skill_and_example():
    old = {"item": 0, "result": "matched", "reasoningStatus": "valid", "started": 1}
    lesson = FractionLesson([old])
    lesson.page_reply("2x+3=9")
    review = lesson.turn("review earlier practice")
    assert review["check"]["elapsedDays"] >= 3 and review["practice"] == "equivalent_fractions"
    lesson.turn("end the check")
    assert lesson.page == "1/2=2/4" and lesson.turn("explain again")["guided"]
