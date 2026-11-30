import pytest

from src.ai.fraction_lesson import CHECKS, reasoning_status, score_answer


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
