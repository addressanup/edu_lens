"""Evaluate spoken independent math answers and explanations locally."""

import re
from dataclasses import dataclass
from fractions import Fraction
from operator import add, mul, sub, truediv

NUMBERS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
NUMBER_WORDS = {word: str(i) for i, word in enumerate(NUMBERS)}
for i, tens in enumerate(TENS, 2):
    NUMBER_WORDS[tens] = str(10 * i)
    for j in range(1, 10):
        NUMBER_WORDS[tens + " " + NUMBERS[j]] = str(10 * i + j)
NUMBER_PATTERN = re.compile(r"\b(?:" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")\b")


def numbers(text):
    text = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text.lower())
    return NUMBER_PATTERN.sub(lambda m: NUMBER_WORDS[m[0]], text)


def score_answer(question, check):
    answer = numbers(question).strip().rstrip(".!?").replace("−", "-").replace("⁄", "/").replace("’", "'")
    answer = re.sub(r"(?<=\d)(?=(?:km|cm|m)\b)", " ", answer)
    answer = re.sub(r"^(?:it is|it's|my answer is|i think it is)\s+", "", answer)
    answer = answer.replace("negative ", "-").replace("minus ", "-")
    if check["skill"] in {"linear", "two_step"}:
        answer = re.sub(r"^x\s*(?:equals|is|=)\s*", "", answer)
    if "denominator" in check:
        fraction = re.fullmatch(r"(-?\d{1,3})\s*(x?)\s*(?:/|out of|over)\s*(\d{1,3})", answer)
        if fraction:
            if int(fraction[3]) != check["denominator"] or bool(fraction[2]) != (
                check["skill"] == "algebraic"
            ):
                return None
            answer = fraction[1]
        elif check["skill"] == "algebraic":
            answer = answer.removesuffix("x").rstrip()
    amount = re.fullmatch(r"(-?\d{1,3})(?:\s+(.+))?", answer)
    if not amount or (amount[2] and amount[2] not in check.get("units", ())):
        return None
    return int(amount[1]) == check["answer"]


_NUMBER = r"-?\d+(?:/\d+|\.\d+)?"
_DENOMINATORS = {
    "half": 2,
    "halves": 2,
    "third": 3,
    "quarter": 4,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
    "eleventh": 11,
    "twelfth": 12,
    "sixteenth": 16,
    "eighteenth": 18,
    "twentieth": 20,
    "hundredth": 100,
}
_SPOKEN_FRACTION = re.compile(r"\b(a|\d+) (" + "|".join(_DENOMINATORS) + r")s?\b")
_OPERATIONS = {"plus": add, "minus": sub, "times": mul, "divided by": truediv}
_CLAIM = re.compile(
    rf"(?<![\w.])({_NUMBER}) (plus|minus|times|divided by) ({_NUMBER}) "
    rf"(?:is|equals|makes) ({_NUMBER})\b"
)
_PRODUCT = re.compile(
    rf"(?<![\w./-])({_NUMBER})(?: ?(x))? times ({_NUMBER})(?: ?(x))? "
    rf"(?:is|equals|makes) ({_NUMBER})(?: ?(x))?(?![\w/:]|\.\d)"
)
_DECLINES = re.compile(r"\b(?:guess\w*|skip|pass|no idea|don.t know|do not know)\b")
_TERM_NAME = (
    r"(?:each (?:number|term|quantity|part)|each of (?:the |both )?(?:numbers|terms)|"
    r"(?:the )?(?:numerator|denominator|top|bottom))"
)
_SELF_ADD = re.compile(
    rf"\badd(?:ed|ing)? ({_TERM_NAME}) to itself"
    rf"(?: and (?:(?:i )?add(?:ed|ing)? )?({_TERM_NAME}) to itself)?\b"
)


@dataclass(frozen=True)
class MethodEvidence:
    status: str
    gap: str | None = None
    correction: str | None = None


_RESULT = re.compile(
    r"\b(?:(?P<explicit>(?:(?:my |the )?(?:final answer|answer|result|fraction|ratio|coefficient) "
    r"(?:is|was|equals)|(?:so )?x (?:is|equals)|actually (?:it is|it's)))|to get|giving me|(?:so |and )?i got|and got) "
)
_RESULT_PAIR = re.compile(r"(-?\d+)\s*(x?)\s*(/|:| to )\s*(-?\d+)(?![\w/]|\.\d)")
_WRITTEN_PAIR = r"(-?\d+)\s*(x?)\s*([/:])\s*(-?\d+)"
_PAIR_EQUALITY = re.compile(rf"(?<![\w./:-]){_WRITTEN_PAIR} equals {_WRITTEN_PAIR}(?![\w/:]|\.\d)")
_ARITHMETIC_WORD = r"\b(?:plus|minus|times|divided by)\b"
_RATIO_UNIT = re.compile(
    r"\s*\b(parts? (?:red|blue)|red|blue|notebooks?|dollars?|cents?|"
    r"(?:centi|kilo)?met(?:er|re)s?|cm|km|m)\b"
)
_ARITHMETIC_SYMBOLS = str.maketrans(
    {"−": "-", "×": " times ", "*": " times ", "÷": " divided by ", "+": " plus ", "=": " equals "}
)


def _unit_name(unit):
    unit = unit.removeprefix("parts ").removeprefix("part ").removesuffix("s").replace("metre", "meter")
    return {"cm": "centimeter", "km": "kilometer", "m": "meter"}.get(unit, unit)


def _ratio_input_units(check):
    given = {_unit_name(match[1]) for match in _RATIO_UNIT.finditer(check["question"].lower())}
    return given - {_unit_name(unit) for unit in check["units"]}


def _requested_quantity(tail, check, *, explicit, input_quantity=False):
    """Recognize the unit on a final answer, allowing an explanation after the value."""
    if check["skill"] != "ratio":
        return False, None
    unit = _RATIO_UNIT.match(tail)
    if unit and not explicit and tail[unit.end():].strip(" .!?") and not re.match(
        r" (?:instead of|rather than|in total|altogether)\b", tail[unit.end():]
    ):
        return False, None
    # In "and got 15 apples" the trailing noun is part of the answer, even
    # without an explicit "my answer is". Leave intermediate steps alone.
    ends_with_unit = re.fullmatch(r" [a-z]+[.!?]*", tail)
    if unit is None and (not (explicit or ends_with_unit) or not re.match(r" [a-z]", tail) or re.match(
        r" (?:and|but|because|since|when|as|for|in total|altogether|which|so|after|before|then)\b", tail
    )):
        return False, None
    units = _ratio_input_units(check) if input_quantity else {_unit_name(name) for name in check["units"]}
    if (unit and _unit_name(unit[1]) in units
            and not re.match(r" (?:per|each|apiece)\b", tail[unit.end():])):
        return True, None
    if input_quantity:
        return True, MethodEvidence("guessed_or_unclear", correction="Could you check the units on the first quantity?")
    return True, MethodEvidence(
        "guessed_or_unclear", correction=f"Could you restate your result in {check['units'][0]}?"
    )


def _consistent_rate_units(tail, check):
    numerator = _RATIO_UNIT.match(tail)
    if not numerator:
        return True
    divider = re.match(r" (?:per|for each) ", tail[numerator.end():])
    if not divider:
        return False
    denominator = _RATIO_UNIT.match(tail, numerator.end() + divider.end())
    output_units = {_unit_name(name) for name in check["units"]}
    return bool(denominator and _unit_name(numerator[1]) in output_units
                and _unit_name(denominator[1]) in _ratio_input_units(check))


def _conclusion(words, check):
    """Check a stated final value separately from a scaling factor or an intermediate calculation."""
    mismatch = MethodEvidence(
        "misconception", correction="Could you check the result you stated and restate your calculation?"
    )
    for equality in _PAIR_EQUALITY.finditer(words):
        if re.search(_ARITHMETIC_WORD + r"\s*$", words[:equality.start()]):
            continue  # In "1/4 plus 1/4 equals 2/4" the left side includes both fractions.
        top, variable, _, bottom, other_top, other_variable, _, other_bottom = equality.groups()
        if variable != other_variable or not int(bottom) or not int(other_bottom):
            return mismatch
        if Fraction(int(top), int(bottom)) != Fraction(int(other_top), int(other_bottom)):
            return mismatch
    for marker in _RESULT.finditer(words):
        if marker[0] in ("x equals ", "x is ") and re.search(
            r"\b(?:times|plus|minus|divided by)\s*$", words[:marker.start()]
        ):
            continue  # The variable belongs to a longer left-hand side, such as "3 times x = 15".
        claimed = words[marker.end() :]
        pair = _RESULT_PAIR.match(claimed)
        if not pair:
            value = re.match(rf"({_NUMBER})(?![\w/:]|\.\d)", claimed)
            if marker["explicit"] and not value:
                return MethodEvidence(
                    "guessed_or_unclear", correction="Could you restate the value you found?"
                )
            if value:
                tail = claimed[value.end():]
                if marker["explicit"] and re.match(r" (?:plus|minus|times|divided by)\b", tail):
                    return MethodEvidence("guessed_or_unclear", correction="Could you give the value of that expression?")
                # "To get 3 dollars per notebook" can be an intermediate rate.
                final_quantity, correction = _requested_quantity(tail, check, explicit=bool(marker["explicit"]))
                if correction:
                    return correction
                if Fraction(value[1]) == check["answer"]:
                    continue
                if marker["explicit"] or final_quantity:
                    return mismatch
                # "I got 3" can describe a correct intermediate rate. Preserve
                # the numerical answer while asking how it leads to the result.
                if marker[0].endswith("got ") and not tail.strip(" .!?"):
                    return MethodEvidence("guessed_or_unclear", correction="How does that lead to your answer?")
            continue
        if not marker["explicit"] and re.search(
            r"\bdivid(?:e|ed) [\d./]+ by [\d./]+\s*$", words[: marker.start()]
        ):
            continue
        top, variable, separator, bottom = pair.groups()
        if marker.start() == 0 and marker[0] in ("the fraction is ", "the ratio is "):
            source = check["display"].split("=")[0].replace(" ", "")
            if source == top + variable + separator.strip().replace("to", ":") + bottom:
                continue
        if check["skill"] == "ratio" and separator in (":", " to "):
            target = int(check["display"].split("=")[1].split(":")[0])
            if int(top) != target or int(bottom) != check["answer"]:
                return mismatch
        elif "denominator" in check and separator == "/":
            if not int(bottom) or Fraction(int(top), int(bottom)) != Fraction(
                check["answer"], check["denominator"]
            ):
                return mismatch
            if int(bottom) != check["denominator"] or bool(variable) != (check["skill"] == "algebraic"):
                return MethodEvidence(
                    "guessed_or_unclear",
                    correction="Could you restate the fraction in the form the question asks for?",
                )
        elif marker["explicit"] and (
            separator != "/" or not int(bottom) or Fraction(int(top), int(bottom)) != check["answer"]
        ):
            return mismatch
    return None


def _scaled_term(product, words, check, first, second, factor):
    before, after = words[:product.start()], words[product.end():]
    if re.search(r"\b(?:didn't|did not|never) (?:use|try|do) $", before):
        return MethodEvidence("guessed_or_unclear")
    unit = _RATIO_UNIT.match(after)
    tail = after[unit.end():] if unit else after
    # A product ends at a clause boundary. In "9x^2" or "6 minus 1" the
    # matched prefix is only part of the result. "8 is not right" rejects it.
    if not re.match(r"\s*(?:$|[.!?](?=\s|$)|(?:and|then|so|because)\b)", tail):
        return MethodEvidence("guessed_or_unclear", correction="Could you state the final result of each multiplication?")
    a, ax, b, bx, result, result_x = product.groups()
    left, right = Fraction(a), Fraction(b)
    if right == factor and left in (first, second):
        term = left
    elif left == factor and right in (first, second):
        term = right
    else:
        return MethodEvidence("guessed_or_unclear", correction="How do those factors relate to the two original quantities?")
    if left * right != Fraction(result):
        return MethodEvidence("misconception", correction="Could you check the arithmetic in that calculation?")
    if ax or bx or result_x:
        variable_terms = [value for value, variable in ((left, ax), (right, bx)) if variable]
        if check["skill"] != "algebraic" or term != first or variable_terms != [first] or not result_x:
            return MethodEvidence("misconception", correction="Could you check where the variable belongs in that product?")
    if check["skill"] != "ratio" and unit:
        return MethodEvidence("guessed_or_unclear", correction="What do the units in that calculation represent?")
    _, correction = _requested_quantity(after, check, explicit=True, input_quantity=term == first)
    return correction or term


def _scale_reasoning(words, check, claims):
    factor = Fraction(str(check["factor"]))
    first, second = map(int, re.findall(r"\d+", check["display"].split("=")[0]))
    # Adding each number to itself demonstrates doubling. Adding one fixed amount to both does not.
    doubled = set()
    for repetition in _SELF_ADD.finditer(words):
        phrase = repetition[0]
        if "each" in phrase or "numerator" in phrase or "top" in phrase:
            doubled.add(first)
        if "each" in phrase or "denominator" in phrase or "bottom" in phrase:
            doubled.add(second)
    words = _SELF_ADD.sub(" ", words)
    for claim in claims:
        left, operator, right, _ = claim.groups()
        if operator == "plus" and Fraction(left) == Fraction(right):
            doubled.add(Fraction(left))
            words = words.replace(claim[0], " ")
    if re.search(r"\b(?:add(?:ed)?|plus|subtract(?:ed)?)\b", words):
        if re.search(r"\b(?:add(?:ed)?|subtract(?:ed)?) -?\d+ (?:to|from) (?:both|each)\b", words):
            return MethodEvidence("misconception", "additive_scaling")
        return MethodEvidence("guessed_or_unclear")
    if re.search(
        r"\bonly (?:(?:doubled?|tripled?|quadrupled?|multipl(?:y|ied)|scal(?:e|ed)) )?"
        rf"(?:the )?(?:top|bottom|numerator|denominator|coefficient)\b(?! and {_TERM_NAME}\b)", words
    ):
        if _PRODUCT.search(words):
            return MethodEvidence("guessed_or_unclear", correction="Which of the original quantities did you scale?")
        return MethodEvidence("misconception", "scale_factor")
    # A division used to find the factor has different operands from the multiplication.
    words = re.sub(rf"\bdivid(?:e|ed) ({_NUMBER}) by ({_NUMBER})\b", r"\1 divided by \2", words)
    division = re.search(
        rf"(?<![\w./-])({_NUMBER}) divided by ({_NUMBER})(?: (?:to get|is|equals) ({_NUMBER}))?\b", words
    )
    goes_into = re.search(
        rf"\b({_NUMBER}) goes into ({_NUMBER}) (twice|thrice|{_NUMBER})(?: times)?\b", words
    )
    derived = False
    if division or goes_into:
        is_ratio = check["skill"] == "ratio"
        base, partner = (first, second) if is_ratio else (second, first)
        if division:
            dividend, divisor, quotient = division.groups()
        else:
            divisor, dividend, quotient = goes_into.groups()
            quotient = {"twice": "2", "thrice": "3"}.get(quotient, quotient)
        dividend, divisor = Fraction(dividend), Fraction(divisor)
        if not divisor or (quotient and Fraction(quotient) != dividend / divisor):
            return MethodEvidence("misconception", correction="Could you check the division in your calculation?")
        target = base * factor
        factor_check = division or goes_into
        if is_ratio and (dividend, divisor) == (second, first):
            # The learner found the amount per unit. Apply it to the new quantity.
            multiplicand = target
            if quotient and not _consistent_rate_units(words[factor_check.end():], check):
                return MethodEvidence("guessed_or_unclear", correction="Could you restate the units of your rate?")
        elif (dividend, divisor) == (target, base):
            multiplicand = partner
        else:
            return MethodEvidence("guessed_or_unclear")
        multiplier = dividend / divisor
        words = words[: factor_check.start()] + " " + words[factor_check.end() :]
        words = re.sub(rf"\bmultipl(?:y|ied) ({_NUMBER}) by ", r"\1 times ", words)
        product = re.search(
            rf"(?<![\w./-])({_NUMBER}) times ({_NUMBER})(?: (?:is|equals|to get) ({_NUMBER}))?\b",
            words,
        )
        if product:
            left, right, result = product.groups()
            derived = {Fraction(left), Fraction(right)} == {multiplicand, multiplier} and (
                result is None or Fraction(result) == check["answer"]
            )
            if not derived:
                return MethodEvidence("misconception")
            if result:
                _, correction = _requested_quantity(words[product.end():], check, explicit=True)
                if correction:
                    return correction
            words = words[: product.start()] + " " + words[product.end() :]
    if re.search(r"\bdivid(?:e|ed)\b", words):
        return (
            MethodEvidence("misconception", "scale_factor")
            if division or goes_into
            else MethodEvidence("guessed_or_unclear")
        )

    # A complete multiplication identifies the original term in either operand position.
    # Remove it before reading bare phrases such as "both times two" for their multiplier.
    products = set()
    for claim in reversed(list(_PRODUCT.finditer(words))):
        term = _scaled_term(claim, words, check, first, second, factor)
        if isinstance(term, MethodEvidence):
            return term
        products.add(term)
        words = words[:claim.start()] + " " + words[claim.end():]

    both = re.search(
        r"\b(?:both|each|top and (?:the )?bottom|numerator and (?:the )?denominator|same factor)\b", words
    )
    pair = re.search(rf"\b{first}x? and {second}\b", words)
    scale = re.search(r"\b(?:doubled?|tripled?|quadrupled?|multipl(?:y|ied)|times|scal(?:e|ed))\b", words)
    factors = [Fraction(value) for value in re.findall(rf"\b(?:by|times) ({_NUMBER})\b", words)]
    names = {"double": 2, "triple": 3, "quadruple": 4}
    factors.extend(names[word] for word in re.findall(r"\b(double|triple|quadruple)d?\b", words))
    if any(value != factor for value in factors):
        return MethodEvidence("misconception", "scale_factor")
    if {first, second} <= doubled:
        return MethodEvidence("valid") if factor == 2 else MethodEvidence("misconception", "scale_factor")
    invariant = re.search(r"\b(?:same|common) (?:factor|number|multiplier)\b", words)
    return MethodEvidence(
        "valid" if derived or {first, second} <= products
        or ((both or pair) and scale and (factors or invariant or products)) else "guessed_or_unclear"
    )


def _matches_substitution(words, check):
    # Rebuild the left side with the item's answer, including any stated intermediate product.
    answer, operand = check["answer"], check["operand"]
    rhs = int(check["display"].split("=")[1])
    coefficient = check.get("divisor", operand if check["inverse"] == "divide" else None)
    expression = str(answer)
    if multiplier := check.get("multiplier"):
        expression = rf"{answer} divided by {multiplier}(?: (?:is|equals) {answer // multiplier})?"
    elif coefficient:
        expression = rf"(?:{coefficient} times {answer}|{answer} times {coefficient})"
        if check.get("divisor"):
            expression += rf"(?: (?:is|equals) {coefficient * answer})?"
    if check["inverse"] != "divide":
        operator = "plus" if check["inverse"] == "subtract" else "minus"
        expression += rf" {operator} {operand}"
    return re.search(rf"(?<![\d./-])\b{expression} (?:is|equals) {rhs}\b(?![./]\d)", words)


def _stated_result_error(words, expected):
    result = re.match(
        rf"\s*(?:(?:(?:to|from|on) )?(?:both sides|each side) )?"
        rf"(?:to get|(?:and|so) (?:i )?got|to make|(?:which )?(?:is|equals)|giving me)\b(?: ({_NUMBER})\b)?",
        words,
    )
    if result:
        if result[1] is None:
            return "guessed_or_unclear"
        if Fraction(result[1]) != expected:
            return "misconception"
    return None


@dataclass(frozen=True)
class EquationStep:
    operation: str
    operand: Fraction
    starting_value: Fraction | None = None

    def demonstrates(self, expected):
        return (
            self.operation == expected.operation
            and self.operand == expected.operand
            and self.starting_value in (None, expected.starting_value)
        )

    def result(self):
        return {"add": add, "subtract": sub, "divide": truediv, "multiply": mul}[self.operation](
            self.starting_value, self.operand
        )


def _inverse_steps(check):
    rhs = Fraction(check["display"].split("=")[1].strip())
    steps = [EquationStep(check["inverse"], Fraction(check["operand"]), rhs)]
    if divisor := check.get("divisor"):
        steps.append(EquationStep("divide", Fraction(divisor), steps[0].result()))
    if multiplier := check.get("multiplier"):
        steps.append(EquationStep("multiply", Fraction(multiplier), steps[0].result()))
    return steps


_INSTRUCTION = re.compile(
    rf"\b(?:(?P<add>add(?:ed)?)|(?P<subtract>subtract(?:ed)?)|"
    rf"(?P<divide>divid(?:e|ed)(?: (?:both sides|each side|it|that))? by)|"
    rf"(?P<multiply>multipl(?:y|ied)(?: (?:both sides|each side|it|that))? by)) (?P<operand>{_NUMBER})\b"
    r"|\b(?P<halve>cut (?:it|that|both sides) in half|halv(?:e|ed) (?:it|that|both sides))\b"
)
_ONE_SIDE = re.compile(
    r"\b(?:only|just) (?:the )?(?:left|right|1|one) side\b|"
    r"\b(?:the )?(?:left|right|1|one) side (?:only|alone)\b|"
    r"\b(?:to|from|on) (?:the )?(?:left|right|1) side\b(?! (?:and|as well as) (?:on |from |to )?(?:the )?(?:left|right|other))|"
    r"\b(?:the )?(?:left|right|1) side by\b"
)
_CLAIM_ACTION = {"plus": "add", "minus": "subtract", "times": "multiply", "divided by": "divide"}


def _equation_reasoning(words, check, claims, substitution):
    if _ONE_SIDE.search(words) and re.search(
        r"\b(?:add(?:ed)?|subtract(?:ed)?|divid(?:e|ed)|multipl(?:y|ied)|halv(?:e|ed)|cut)\b", words
    ):
        return MethodEvidence("misconception", "inverse_operation")

    expected = _inverse_steps(check)
    evidence = []
    for claim in claims:
        left, operation, right, _ = claim.groups()
        step = EquationStep(_CLAIM_ACTION[operation], Fraction(right), Fraction(left))
        evidence.append((claim.start(), step, False))

    for instruction in _INSTRUCTION.finditer(words):
        if substitution and substitution.start() <= instruction.start() < substitution.end():
            continue
        # "15 divided by 3 is 5" already supplies both operands through an arithmetic claim.
        if any(claim.start() <= instruction.start() < claim.end() for claim in claims):
            continue
        following = words[instruction.end() :]
        if instruction["halve"]:
            step = EquationStep("divide", Fraction(2))
        else:
            action = next(action for action in _CLAIM_ACTION.values() if instruction[action])
            start = re.match(rf" (?:from|to) ({_NUMBER})\b", following)
            step = EquationStep(
                action, Fraction(instruction["operand"]), Fraction(start[1]) if start else None
            )
            if start:
                following = following[start.end() :]
        demonstrated = next((operation for operation in expected if step.demonstrates(operation)), None)
        if demonstrated and (error := _stated_result_error(following, demonstrated.result())):
            return MethodEvidence(error)
        evidence.append((instruction.start(), step, True))

    # An arithmetic description and a verbal description may demonstrate the same step.
    completed = 0
    for _, step, instruction in sorted(evidence, key=lambda observation: observation[0]):
        if completed < len(expected) and step.demonstrates(expected[completed]):
            completed += 1
        elif completed and step.demonstrates(expected[completed - 1]):
            continue
        elif instruction and completed and step.operation == "divide" and expected[-1].operation == "divide":
            return MethodEvidence("misconception", "inverse_operation")
        else:
            # A learner may be using another correct method. Ask for the missing connection.
            return MethodEvidence("guessed_or_unclear")
    return MethodEvidence("valid" if substitution or completed == len(expected) else "guessed_or_unclear")


def declined_reasoning(text):
    return bool(_DECLINES.search(text.lower()))


def assess_method(question, check):
    words = numbers(question.lower()).replace("’", "'")
    # The local grammar accepts a numeric right-hand side. Keep an unevaluated
    # equality as a clarification instead of comparing just its first operand.
    if re.search(rf"=\s*{_NUMBER}\s*[+−*×÷-]\s*[-−]?\d", words):
        return MethodEvidence("guessed_or_unclear", correction="Could you give the value of that expression?")
    words = words.translate(_ARITHMETIC_SYMBOLS)
    words = re.sub(r"(?<=[\dx])\s*-\s*(?=-?\d)", " minus ", words)
    # Preserve coefficients before commas and semicolons are removed. A separate
    # clause beginning with "x = ..." states a solution that still needs checking.
    words = re.sub(r"(\d)\s+x(?=\s+(?:equals|is)\b)", r"\1x", words)
    words = re.sub(r"\b(\d+) point (\d+(?: \d)*)\b", lambda m: m[1] + "." + m[2].replace(" ", ""), words)
    words = _SPOKEN_FRACTION.sub(lambda m: f"{1 if m[1] == 'a' else m[1]}/{_DENOMINATORS[m[2]]}", words)
    words = re.sub(r"(?<=[\dx])(?:\s*/\s*| (?:over|out of) )(?=\d)", "/", words)
    words = re.sub(r"(?<=\d)(?=(?:km|cm|m)\b)", " ", words)
    if re.search(r"/0+\b", words):
        return MethodEvidence("misconception")
    def mixed_number(match):
        # In "equals 6 and 3/2 times 10", the fraction starts the next calculation.
        if re.search(r"(?:equals|is|makes)\s*$", words[:match.start()]) and re.match(
            r"\s+" + _ARITHMETIC_WORD, words[match.end():]
        ):
            return match[0]
        return str(int(match[1]) + Fraction(match[2]))

    words = re.sub(r"\b(\d+) and (\d+/\d+)\b", mixed_number, words)
    words = re.sub(r"[,;]", " ", words)
    words = " ".join(words.split())
    # A complete quotient with a scalar result is also a division step. Leave
    # fractional operands inside larger calculations intact.
    words = re.sub(
        r"(?<![\w./:-])(-?\d+)/(\d+)(?= (?:equals|is) -?\d+(?:\.\d+)?(?![\w/:]|\.\d))",
        lambda match: match[0] if re.search(_ARITHMETIC_WORD + r"\s*$", words[:match.start()])
        else f"{match[1]} divided by {match[2]}",
        words,
    )
    if re.search(r"\b(?:not|never|didn.t) (?:double|triple|multiply|divide|add|subtract)", words):
        return MethodEvidence("guessed_or_unclear")
    if _DECLINES.search(words):
        return MethodEvidence("guessed_or_unclear")
    words = re.sub(r"\bnegative (?=\d)", "-", words)
    if conclusion := _conclusion(words, check):
        return conclusion
    scale = check["skill"] in {"fractions", "ratio", "algebraic"}
    substitution = None if scale else _matches_substitution(words, check)
    # A result can also start the next claim ("3 times 5 is 15 plus 2 is 17").
    claims = []
    offset = 0
    while claim := _CLAIM.search(words, offset):
        offset = claim.start(4)
        if substitution and substitution.start() <= claim.start() and claim.end() <= substitution.end():
            # In "3 times 5 plus 2 is 17", the fragment "5 plus 2 is 17" is not a separate claim.
            continue
        if re.search(_ARITHMETIC_WORD + r"\s*$", words[:claim.start()]):
            return MethodEvidence("guessed_or_unclear", correction="Could you restate the calculation in smaller steps?")
        left, operation, right, result = claim.groups()
        if operation == "divided by" and Fraction(right) == 0:
            return MethodEvidence("misconception")
        if _OPERATIONS[operation](Fraction(left), Fraction(right)) != Fraction(result):
            return MethodEvidence("misconception", correction="Could you check the arithmetic in that calculation?")
        claims.append(claim)
    if scale:
        return _scale_reasoning(words, check, claims)
    return _equation_reasoning(words, check, claims, substitution)


def reasoning_status(question, check):
    return assess_method(question, check).status
