"""Select an independent exercise using the learner's history and this lesson's work."""

import re

from src.ai.worksheet import TERM

_PROPORTION_SIDE = re.compile(rf"({TERM})[/:]({TERM})")


def expression_key(page):
    """Ignore typography and the order of the two sides of an equality."""
    expression = "".join(page.lower().split()).replace("−", "-")
    expression = re.sub(r"\d+", lambda match: str(int(match[0])), expression)
    return tuple(sorted(expression.split("=")))


def _practice_key(sides):
    if len(sides) == 2:
        left, right = (_PROPORTION_SIDE.fullmatch(side) for side in sides)
        if left and right:
            # a/b = c/d and its rearrangements use the same factors in a*d = b*c.
            a, b = left.groups()
            c, d = right.groups()
            factors = (tuple(sorted((a, d))), tuple(sorted((b, c))))
            # Moving x into a denominator changes which values are permitted.
            variable_denominator = b.endswith("x") or d.endswith("x")
            return ("proportion", variable_denominator, tuple(sorted(factors)))

    # An explicit coefficient or divisor of one can occur on a camera-read equation.
    def simplify_unit(side):
        side = re.sub(r"^(-?)1x", r"\1x", side)
        side = re.sub(r"(?<=x)/1(?=$|[+-])", "", side)
        return re.sub(r"(?<=x)[+-]0$", "", side)

    return tuple(sorted(simplify_unit(side) for side in sides))


def _exercise_forms(check):
    display = check["display"]
    if "?" not in display:
        yield expression_key(display)
        return
    complete = display.replace("?", str(check["answer"]))
    yield expression_key(complete)
    # A worksheet can expose the same worked proportion with any of its terms blank.
    for term in re.finditer(r"-?\d+", complete):
        prefix = complete[: term.start()] + "?"
        suffix = complete[term.end() :]
        yield expression_key(prefix + suffix)
        if suffix.startswith("x"):
            yield expression_key(prefix + suffix[1:])


def is_transfer(previous, candidate):
    return (
        previous["skill"] == candidate["skill"]
        and bool(previous.get("reviewForm"))
        and bool(candidate.get("reviewForm"))
        and previous["reviewForm"] != candidate["reviewForm"]
    )


def select_check(catalog, skill, previous, seen, in_session, retention, parallel=False):
    worked = {_practice_key(sides) for sides in in_session}
    candidates = [
        item
        for item, check in enumerate(catalog)
        if check["skill"] == skill
        and not check.get("retired")
        and item != previous
        and worked.isdisjoint(map(_practice_key, _exercise_forms(check)))
    ]
    if not candidates:
        return None
    if retention or parallel:
        prior = catalog[previous]
        preferred = [item for item in candidates if is_transfer(prior, catalog[item]) == retention]
        candidates = preferred or candidates
        if retention:
            # A difficulty change offers variation even if the underlying form stays the same.
            other_band = [item for item in candidates if catalog[item]["band"] != prior["band"]]
            candidates = other_band or candidates
    # Within the least recently practised set, rotate in catalog order.
    return min(candidates, key=lambda item: (seen.get(item, 0), item <= previous, item))
