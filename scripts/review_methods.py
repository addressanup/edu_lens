"""Check independent-method grading against engineering examples or blind educator labels."""

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import get_args

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_evidence import ROOT, candidate_fingerprint, fingerprint
from scripts.review_input import (
    ReviewError,
    original_fields,
    read_review,
    require,
    tool_digest,
    valid_text,
    validate_header,
)
from src.ai.attempts import Attempt, Gap, Reason
from src.ai.catalog import CHECKS
from src.ai.fraction_lesson import EXAMPLES, FractionLesson

CORPUS = ROOT / "tests/fixtures/methods_v1.json"
ENGINEERING = {"valid": "credit", "incorrect": "review", "contradictory": "correct", "ambiguous": "clarify"}
# Previously seen fictional typed inputs for blind educator judgment. These have no answer key.
NOTATION = {
    0: ("3/4 × 2/2 = 6/8", "3/4 × 2/2 = 6/4", "6/8"),
    11: ("3x+2=17; 3x=15; x=5", "(17-2)/3=5", "3x+2=17; 3x=19; x=5", "(17-2)/2=5", "x=5"),
}
# Each judgment specifies both what a family report can say and what the learner gets to do next.
OUTCOMES = {
    "credit": ("valid", "finished"),
    "review": ("misconception", "finished"),
    "correct": ("misconception", "clarify"),
    "clarify": ("guessed_or_unclear", "clarify"),
    "declined": ("guessed_or_unclear", "finished"),
}
SETS = ("reference", "notation", "heldOut")
VERSION = 2
# Only these structured lesson values can leave the comparator, even on disagreements.
OBSERVED_LABELS = {
    "answer": (*get_args(Attempt.model_fields["result"].annotation), None),
    "method": (*get_args(Reason), None),
    "gap": (*get_args(Gap), None),
    "phase": ("page", "confirm", "guided", "attempt", "reason", "clarify", "finished", "support", "assessment"),
}


def _corpus():
    corpus = json.loads(CORPUS.read_text())
    cases = corpus["cases"]
    require(corpus["version"] == 1 and [case["item"] for case in cases] == list(range(15)),
            "Expected the 15 original questions in the version 1 method corpus.")
    return cases


def _identity():
    return fingerprint({
        "candidate": candidate_fingerprint(),
        "reviewTool": tool_digest(__file__),
        "corpus": _corpus(),
        "worksheetVersion": VERSION,
        "notation": NOTATION,
    })


def _blank(identity):
    questions = []
    for case in _corpus():
        item = case["item"]
        question = CHECKS[item]
        # Order by the text digest so position does not reveal the engineering category.
        methods = sorted((case[kind] for kind in ENGINEERING), key=fingerprint)
        questions.append({
            "item": item, "question": question["question"], "display": question["display"],
            "givenAnswer": question["answer"],
            "reference": [{"explanation": method, "judgment": None} for method in methods],
            "notation": [{"explanation": text, "judgment": None} for text in sorted(NOTATION.get(item, ()), key=fingerprint)],
            "heldOut": [{"explanation": "", "judgment": None}],
        })
    return {"version": VERSION, "candidateSha256": identity, "reviewer": "", "questions": questions}


def template():
    return _blank(_identity())


def _normalized(text):
    # Keep grouping and operations. Spaces and common keyboard spellings of the
    # same expression cannot turn a published example into a fresh one.
    words = unicodedata.normalize("NFKC", text).casefold()
    words = words.translate(str.maketrans({"×": "*", "·": "*", "÷": "/", "⁄": "/", "−": "-"}))
    words = re.sub(r"(?<=\d)\s*x\s*(?=\d)", "*", words)
    return " ".join(re.findall(r"\d+|[^\W\d_]+|_+|\.(?=\d)|[-+=*/:<>%()^\[\]{}]", words))


def _observed(item, explanation):
    check = CHECKS[item]
    history = [{"item": other["id"], "result": "asked", "started": 1} for other in CHECKS if other["id"] != item]
    lesson = FractionLesson(history, clock_ms=lambda: 86_400_000)
    lesson.page_reply(EXAMPLES[check["skill"]])
    lesson.turn("yes")
    offered = (lesson.turn("my turn") or {}).get("check") or {}
    require(offered.get("item") == item, f"The lesson did not offer question {item}.")
    answer = (lesson.turn(str(check["answer"])) or {}).get("check") or {}
    require(answer.get("result") == "matched", f"The lesson rejected the given answer for question {item}.")
    reply = lesson.turn(explanation) or {}
    evidence = reply.get("check") or {}
    return {
        "item": evidence.get("item"), "answer": evidence.get("result"), "method": evidence.get("reasoningStatus"),
        "phase": lesson.phase, "gap": evidence.get("gap"),
    }


def _results(rows):
    counts = Counter()
    differences = []
    positions = Counter()
    for item, explanation, judgment in rows:
        positions[item] += 1
        actual = _observed(item, explanation)
        require(type(actual) is dict and actual.keys() == {"item", *OBSERVED_LABELS}
                and (actual["item"] is None or type(actual["item"]) is int and 0 <= actual["item"] < len(CHECKS))
                and all(actual[field] in permitted for field, permitted in OBSERVED_LABELS.items()),
                "The lesson returned an unrecognized method observation.")
        method, phase = OUTCOMES[judgment]
        counts["cases"] += 1
        if (actual["item"] == item and actual["answer"] == "matched"
                and (actual["method"], actual["phase"]) == (method, phase)
                and (judgment == "review" or actual["gap"] is None)):
            counts["agree"] += 1
            continue
        counts["falseCredits"] += int(actual["method"] == "valid" and method != "valid")
        counts["falseMisconceptions"] += int(actual["method"] == "misconception" and method != "misconception")
        differences.append({"item": item, "row": positions[item], "expected": judgment, "observed": actual})
    return {key: counts[key] for key in ("cases", "agree", "falseCredits", "falseMisconceptions")} | {
        "differences": differences,
    }


def baseline():
    identity = _identity()
    rows = [(case["item"], case[kind], judgment) for case in _corpus() for kind, judgment in ENGINEERING.items()]
    result = _results(rows)
    require(identity == _identity(), "The candidate changed during the comparison.")
    return {"status": "blocked" if result["differences"] else "engineering examples agree",
            "candidateSha256": identity, "reference": result}


def _review_rows(review, original):
    questions = review.get("questions")
    require(isinstance(questions, list) and len(questions) == len(original["questions"]), "Review all 15 questions.")
    used = {_normalized(row["explanation"]) for group in original["questions"]
            for name in ("reference", "notation") for row in group[name]}
    rows = {name: [] for name in SETS}
    for group, source in zip(questions, original["questions"], strict=True):
        item = source["item"]
        require(original_fields(group, source, SETS), f"Question {item} was changed, repeated or misplaced.")
        for name in SETS:
            fixed = name != "heldOut"
            entries = group[name]
            require(isinstance(entries, list) and (len(entries) == len(source[name]) if fixed else bool(entries)),
                    f"Restore the {name} cases for question {item}.")
            for index, entry in enumerate(entries):
                require(type(entry) is dict and entry.keys() == {"explanation", "judgment"},
                        f"Invalid {name} entry for question {item}.")
                explanation, judgment = entry["explanation"], entry["judgment"]
                require(valid_text(explanation, 1000), f"Question {item} needs a {name} explanation of 1 to 1,000 characters.")
                if fixed:
                    require(explanation == source[name][index]["explanation"],
                            f"Restore the original {name} wording and order for question {item}.")
                else:
                    normalized = _normalized(explanation)
                    require(normalized and normalized not in used, f"Question {item} needs a distinct held-out explanation.")
                    used.add(normalized)
                require(type(judgment) is str and judgment in OUTCOMES, f"Missing or invalid {name} judgment for question {item}.")
                rows[name].append((item, explanation, judgment))
    require(set(ENGINEERING.values()) <= {judgment for _, _, judgment in rows["heldOut"]},
            "Include credit, review, correct and clarify judgments across the held-out set.")
    return rows


def compare(review):
    identity = _identity()
    original = _blank(identity)
    validate_header(review, original)
    rows = _review_rows(review, original)
    report = {name: _results(rows[name]) for name in SETS}
    require(identity == _identity(), "The candidate changed during the comparison.")
    return {"status": "blocked" if any(result["differences"] for result in report.values()) else "reviewed cases agree",
            "candidateSha256": identity, "reviewSha256": fingerprint(review), **report}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("template", help="print the blank educator worksheet")
    commands.add_parser("baseline", help="check the engineering examples")
    commands.add_parser("compare", help="compare a completed worksheet").add_argument("review", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "compare":
            result = compare(read_review(args.review))
        elif args.command == "template":
            result = template()
        else:
            result = baseline()
    except ReviewError as error:
        result = {"status": "blocked", "reason": str(error)}
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, OverflowError):
        result = {"status": "blocked", "reason": "Could not read the worksheet or complete the offline lesson."}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return int(result.get("status") == "blocked")


if __name__ == "__main__":
    sys.exit(main())
