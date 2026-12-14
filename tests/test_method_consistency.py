"""Check that spoken and typed explanations receive feedback on the math in the question."""

import pytest

from src.ai.catalog import CHECKS
from src.ai.fraction_lesson import EXAMPLES, FractionLesson
from src.ai.math_scoring import assess_method, score_answer


@pytest.mark.parametrize("item,explanation", [
    (5, "I divided three by two to get one and a half. Then I multiplied six by one and a half."),
    (7, "I divided ten by four to get two point five. Then I multiplied six by two point five."),
    (7, "10 ÷ 4 = 2.5 and 6 × 2.5 = 15."),
    (5, "3/2 = 1.5, then 6 * 1.5 = 9."),
    (8, "11 − 7 = 4."),
    (9, "21 / 3 = 7."),
    (11, "3 * 5 + 2 = 17."),
    (11, "17 − 2 = 15, then 15/3 = 5."),
])
def test_equivalent_calculations_receive_credit(item, explanation):
    assert assess_method(explanation, CHECKS[item]).status == "valid"


@pytest.mark.parametrize("item,wrong,right", [
    (5, "I tripled both, so the answer is nine red.", "I tripled both, so the answer is nine blue."),
    (6, "I tripled both, so the answer is 45 notebooks.", "I tripled both, so the answer is 45 dollars."),
    (7, "I multiplied both by 1.5 and the answer is 15 centimeters.",
        "I multiplied both by 1.5 and the answer is 15 kilometers."),
    (11, "I subtracted two then divided by three, so x = −5.", "I subtracted two then divided by three, so x = 5."),
    (11, "3 × 5 + 2 = 17; x = −5.", "3 × 5 + 2 = 17; x = 5."),
    (0, "I doubled both. 3 × 2 = 7.", "I doubled both. 3 × 2 = 6."),
    (0, "I doubled both. 3/4 = 6/10.", "I doubled both. 3/4 = 6/8."),
    (0, "I doubled both to get 6/8, but actually it's 7/8.", "I doubled both to get 6/8."),
    (0, "I doubled both and got seven.", "I doubled both and got six."),
    (6, "I tripled both to get 45 pencils.", "I tripled both to get 45 dollars."),
    (7, "I scaled both by 1.5 and got 15 apples.", "I scaled both by 1.5 and got 15 km."),
    (7, "I scaled both by 1.5 and got 15 cm instead of km.", "I scaled both by 1.5 and got 15 km instead of cm."),
    (5, "I tripled both. 2:3 = 6:8.", "I tripled both. 2:3 = 6:9."),
    (13, "I tripled both, so 3x/4 = 9/12.", "I tripled both, so 3x/4 = 9x/12."),
    (6, "I tripled both, so the answer is 45 dollars per notebook.",
        "I tripled both, so the answer is 45 dollars."),
    (7, "I multiplied both by 1.5, so the answer is 15cm.", "I multiplied both by 1.5, so the answer is 15km."),
    (7, "I multiplied both by 1.5 and the answer is 15 apples.", "I multiplied both by 1.5 and the answer is 15."),
    (7, "10 ÷ 4 = 2.5 and 6 × 2.5 = 15 centimeters.",
        "10 ÷ 4 = 2.5 and 6 × 2.5 = 15 kilometers."),
    (7, "10 ÷ 4 = 2.5 centimeters per kilometer, then 6 × 2.5 = 15.",
        "10 ÷ 4 = 2.5 kilometers per centimeter, then 6 × 2.5 = 15."),
    (6, "15 ÷ 5 = 3 dollars per kilometer, then 15 × 3 = 45.",
        "15 ÷ 5 = 3 dollars per notebook, then 15 × 3 = 45."),
])
def test_learner_can_correct_an_inconsistent_method_and_keep_the_initial_answer(item, wrong, right):
    check = CHECKS[item]
    seen = [{"item": other["id"], "started": 1, "result": "asked"} for other in CHECKS if other["id"] != item]
    lesson = FractionLesson(seen)
    lesson.page_reply(EXAMPLES[check["skill"]])
    lesson.turn("yes")
    assert lesson.turn("my turn")["check"]["item"] == item
    assert lesson.turn(str(check["answer"]))["check"]["result"] == "matched"
    feedback = lesson.turn(wrong)["check"]
    assert feedback["result"] == "matched"
    assert feedback["reasoningStatus"] != "valid"
    assert "gap" not in feedback
    assert lesson.phase == "clarify"
    assert lesson.turn(right)["check"] == {"result": "matched", "item": item, "reasoningStatus": "valid"}
    assert lesson.phase == "finished"


@pytest.mark.parametrize("words", [
    "I divided ten by four to get three, then multiplied six by three.",
    "I divided ten by four to get two point five, then multiplied four by two point five.",
    "I divided ten by four to get two point five, then multiplied six by two point five to get sixteen.",
    "I divided ten by four to get two point five.",
])
def test_rate_needs_the_right_inputs_and_application(words):
    assert assess_method(words, CHECKS[7]).status != "valid"


def test_partial_expression_is_clarified_without_assigning_a_misconception():
    for method in ("I subtracted seven, so x = 4 + 1.", "I subtracted seven, so x equals four plus one."):
        evidence = assess_method(method, CHECKS[8])
        assert evidence.status == "guessed_or_unclear" and evidence.correction and evidence.gap is None


def test_compound_fraction_equality_is_read_as_a_whole():
    correct = assess_method("I doubled both and 3/8 + 3/8 = 6/8.", CHECKS[0])
    assert correct.status == "valid"
    assert assess_method("I doubled both and 3/8 + 3/8 = 7/8.", CHECKS[0]).status == "misconception"


def test_map_answer_accepts_standard_distance_abbreviation():
    assert score_answer("15km", CHECKS[7]) is True
    assert score_answer("15cm", CHECKS[7]) is None


def test_correct_intermediate_rate_needs_more_work_without_a_misconception():
    evidence = assess_method("I divided ten by four and got 2.5.", CHECKS[7])
    assert evidence.status == "guessed_or_unclear" and evidence.correction and evidence.gap is None


@pytest.mark.parametrize("item,method", [
    (0, "3 × 2 = 6 and 4 × 2 = 8."),
    (0, "Two times three is six, and two times four is eight."),
    (2, "2 × 2 = 4 and 2 × 5 = 10."),
    (5, "2 × 3 = 6 red and 3 × 3 = 9 blue."),
    (6, "3 × 15 = 45 dollars and 3 × 5 = 15 notebooks."),
    (7, "4 × 1.5 = 6 cm and 10 × 1.5 = 15 km."),
    (7, "4 × 3/2 = 6 and 3/2 × 10 = 15."),
    (13, "3 × 3 = 9 and 3 × 4 = 12."),
    (13, "3x × 3 = 9x and 4 × 3 = 12."),
    (14, "4 × 5x = 20x and 4 × 6 = 24."),
])
def test_multiplication_of_both_source_terms_demonstrates_the_method(item, method):
    assert assess_method(method, CHECKS[item]).status == "valid"


@pytest.mark.parametrize("item,method,expected", [
    (0, "2 × 3 = 6 and 3 × 2 = 6.", "guessed_or_unclear"),
    (0, "I doubled both. 3 × 2 = 6 and 5 × 2 = 10.", "guessed_or_unclear"),
    (0, "2 × 3 = 6 and 2 × 4 = 9.", "misconception"),
    (0, "2 × 3 = 6 and 2 × 4 = 8. I tripled both.", "misconception"),
    (5, "2 × 3 = 6 blue and 3 × 3 = 9 blue.", "guessed_or_unclear"),
    (7, "4 × 1.5 = 6 cm and 10 × 1.5 = 15 cm.", "guessed_or_unclear"),
    (6, "5 × 3 = 15 notebooks and 15 × 3 = 45 dollars each.", "guessed_or_unclear"),
    (13, "3x × 3 = 9 and 4 × 3 = 12.", "misconception"),
    (13, "3 × 3 = 9 and 4 × 3 = 12 x.", "misconception"),
    (13, "3x × 3x = 9x and 4 × 3 = 12.", "misconception"),
    (0, "I didn't use 2 × 3 = 6 and 2 × 4 = 8.", "guessed_or_unclear"),
    (0, "2 × 3 = 6 and 2 × 4 = 8 is wrong.", "guessed_or_unclear"),
    (0, "2 × 3 = 6 and 2 × 4 = 8 centimeters.", "guessed_or_unclear"),
    (13, "3x × 3 = 9x^2 and 4 × 3 = 12.", "guessed_or_unclear"),
    (13, "3x × 3 = 9x - 2 and 4 × 3 = 12.", "guessed_or_unclear"),
    (0, "3 times 2 equals 6 minus 1 and 4 times 2 equals 8.", "guessed_or_unclear"),
    (0, "3 × 2 = 6 and 4 × 2 = 8 is not right.", "guessed_or_unclear"),
    (0, "3 × 2 = 6 and 4 × 2 = 8, but I only doubled the top.", "guessed_or_unclear"),
])
def test_scaling_requires_consistent_arithmetic_original_terms_and_units(item, method, expected):
    assert assess_method(method, CHECKS[item]).status == expected


def test_scaling_can_be_clarified_without_changing_the_numerical_result():
    lesson = FractionLesson()
    assert lesson.turn("my turn")["check"]["item"] == 0
    lesson.turn("seven")
    unclear = lesson.turn("I doubled both. 3 × 2 = 6 and 5 × 2 = 10.")
    assert lesson.phase == "clarify"
    assert unclear["check"] == {"item": 0, "result": "revisit", "reasoningStatus": "guessed_or_unclear"}
    corrected = lesson.turn("2 × 3 = 6 and 2 × 4 = 8.")
    assert lesson.phase == "finished"
    assert corrected["check"] == {"item": 0, "result": "revisit", "reasoningStatus": "valid"}
    assert "check the number" in corrected["speech"][0]
