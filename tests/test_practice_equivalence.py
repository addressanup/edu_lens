"""A worked equality stays ineligible when the learner reads it in another form."""

from itertools import product

import pytest

from src.ai.catalog import CHECKS
from src.ai.fraction_lesson import FractionLesson
from src.ai.practice_selection import expression_key, select_check


def can_offer(item, worked):
    check = CHECKS[item]
    return select_check([check], check["skill"], -1, {}, {expression_key(worked)}, False) is not None


@pytest.mark.parametrize("item", [0, 1, 2, 3, 4, 5, 6, 7, 13, 14])
def test_proportion_stays_ineligible_across_notation_reciprocals_and_blank_positions(item):
    check = CHECKS[item]
    complete = check["display"].replace(" ", "").replace("?", str(check["answer"])).replace(":", "/")
    left, right = complete.split("=")
    a, b = left.split("/")
    c, d = right.split("/")
    if check["skill"] == "algebraic":
        arrangements = [(a, b, c, d)]
    else:
        arrangements = [(a, b, c, d), (b, a, d, c), (a, c, b, d), (c, a, d, b)]
    for separator, terms, blank in product(("/", ":"), arrangements, range(5)):
        values = list(terms)
        if blank < 4:
            values[blank] = "?x" if values[blank].endswith("x") else "?"
        first, second = (separator.join(values[:2]), separator.join(values[2:]))
        for page in (f"{first}={second}", f"{second}={first}"):
            assert not can_offer(item, page), (item, page)


@pytest.mark.parametrize("page", ["011=01x+007", "11=x/1+7"])
def test_explicit_unit_coefficient_or_divisor_keeps_worked_equation_ineligible(page):
    assert not can_offer(8, page)


@pytest.mark.parametrize("page", ["3x-0=21", "3x/1+00=21"])
def test_adding_or_subtracting_zero_keeps_the_same_equation_ineligible(page):
    assert not can_offer(9, page)


@pytest.mark.parametrize("item,page", [
    (0, "3/4=9/12"),       # Same ratio, different numbers
    (0, "4/6=6/9"),        # Same missing-number answer would be insufficient
    (0, "3/8=6/4"),        # Same four numbers with a different equality
    (5, "2:3=4:6"),
    (8, "x-7=11"),         # Operation changed
    (8, "-x+7=11"),        # Sign of the variable changed
    (8, "11x+7=11"),       # A trailing one is part of the coefficient
    (8, "x/11+7=11"),      # A leading one is part of the divisor
    (8, "x+3=7"),          # Same solution, different exercise
    (13, "3/4=9/12"),      # Variable is missing
    (13, "3x/4=9/12x"),    # Variable belongs to a different term
    (13, "4/3x=12/9x"),    # The reciprocal is undefined when x is zero
    (13, "3x/9x=4/12"),
])
def test_distinct_worked_problems_do_not_hide_a_fresh_question(item, page):
    assert can_offer(item, page)


def test_guided_ratio_stays_excluded_when_switching_to_fraction_practice():
    lesson = FractionLesson()
    lesson.page_reply("4:3=?:6")
    lesson.turn("yes")
    lesson.turn("read my new page")
    lesson.page_reply("1/2=2/4")
    lesson.turn("yes")
    assert lesson.turn("my turn")["check"]["item"] == 1
