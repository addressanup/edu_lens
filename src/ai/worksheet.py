"""The active worksheet, supported math syntax and local worked guidance."""

import re
from dataclasses import dataclass

TOPICS = {"fractions": "equivalent_fractions", "algebraic": "algebraic_fractions", "ratio": "ratios",
          "linear": "equations", "two_step": "equations"}
EXAMPLES = {"fractions": "1/2=2/4", "algebraic": "2x/5=?x/15", "ratio": "3:4=6:?",
            "linear": "x+3=10", "two_step": "2x+3=11"}
GUIDANCE = {
    "fractions": "Multiply or divide the top and bottom by the same factor to keep the amount equal.",
    "algebraic": "Scale the coefficient and denominator by the same factor. Keep the x attached.",
    "ratio": "Find how one quantity scales, then apply that same factor to its partner.",
    "linear": "Undo the operation on x by applying its inverse to both sides. Check by substitution.",
    "two_step": "Undo the added or subtracted term on both sides first. Then divide both sides by the coefficient of x.",
}
TERM = r"(?:-?\d{1,3}x?|x|\?x?)"
FRACTION = rf"{TERM}/(?:[1-9]\d{{0,2}}x?|x|\?)"
RATIO = rf"{TERM}:{TERM}"


@dataclass(frozen=True)
class ActiveProblem:
    skill: str
    page: str
    version: int = 0

    def changed_to(self, skill, page):
        """Even rereading the same expression invalidates the previous conversation."""
        return ActiveProblem(skill, page, self.version + 1)


def page_skill(page):
    if page.count("?") > 1 or ("?" in page and "=" not in page):
        return None
    if re.fullmatch(rf"{FRACTION}(?:={FRACTION})?", page):
        return "algebraic" if "x" in page else "fractions"
    if re.fullmatch(rf"{RATIO}(?:={RATIO})?", page):
        return "ratio"
    sides = page.split("=")
    if len(sides) == 2:
        left, right = sides if "x" in sides[0] else list(reversed(sides))
        if re.fullmatch(r"-?\d{0,3}x(?:/[1-9]\d{0,2})?(?:[+-]\d{1,3})?", left) and re.fullmatch(r"-?\d{1,3}", right):
            return "two_step" if re.search(r"(?:\dx|/\d+)[+-]", left) else "linear"
    return None


def guided_step(page, skill):
    if page == "1/2=2/4":
        return "Imagine one bar with half shaded. Cut each half in two. The shaded part now covers two of four equal pieces."
    if skill in {"linear", "two_step"}:
        left = next(side for side in page.split("=") if "x" in side)
        term = re.search(r"([+-])(\d+)$", left)
        if re.match(r"-?0+x", left):
            constant = int(term[0]) if term else 0
            other = int(next(side for side in page.split("=") if "x" not in side))
            conclusion = "every value of x works" if constant == other else "there is no solution"
            return f"For {page}, the x term is zero for every x. That leaves {constant} = {other}, so {conclusion}."
        if term:
            action = f"subtract {term[2]} from" if term[1] == "+" else f"add {term[2]} to"
            return f"For {page}, {action} both sides first. What term is left on the x side?"
        if "/" in left:
            divisor = left.split("/")[1]
            return f"For {page}, undo division by {divisor} by multiplying both sides by {divisor}. What does that leave?"
        return f"For {page}, divide both sides by the coefficient of x. How can you check the result?"
    if "=" in page:
        left, right = page.split("=")
        if skill in {"fractions", "algebraic"}:
            if "?" in left:
                left, right = right, left
            top, bottom = left.split("/")
            new_top, new_bottom = right.split("/")
            if new_bottom == "?":
                if "x" in page or int(top) == 0 or int(new_top) == 0:
                    return f"For {page}, set the cross products equal. Which nonzero denominators, if any, make that true?"
                return f"For {page}, how does the numerator change from {top} to {new_top}? Apply that same factor to {bottom} to find the denominator."
            if "?" not in page:
                return f"For {page}, compare the cross products of the numerators and opposite denominators. Are they equal?"
            return f"For {page}, how does the denominator change from {bottom} to {new_bottom}? Apply that factor to the numerator too."
        return f"For {page}, compare corresponding quantities in the two ratios. Which pair gives you the scale factor?"
    return f"For {page}, try an equivalent form. {GUIDANCE[skill]}"
