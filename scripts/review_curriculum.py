"""Compare an educator's answers and judgments on repeat practice with the local curriculum."""

import argparse
import json
import sys
from itertools import combinations
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_evidence import ROOT, candidate_fingerprint, fingerprint
from scripts.review_input import (
    ReviewError,
    original_fields,
    read_review,
    require,
    tool_digest,
    validate_header,
)
from src.ai.catalog import CHECKS, indexed_checks
from src.ai.math_scoring import score_answer
from src.ai.practice_selection import is_transfer

PROPOSALS = ROOT / "data/curriculum/practice/proposed_checks.json"
# Version 1 engineering expectations for the published and staged questions.
ANSWERS = (6, 4, 4, 15, 12, 9, 45, 15, 4, 7, 8, 5, 7, 9, 20, 21, 12)
DIFFERENT_FORMS = {(5, 6), (5, 7), (6, 7), (8, 9), (9, 10), (11, 15), (12, 15)}


def curriculum():
    """Return the published and proposed questions used only for independent review."""
    proposals = json.loads(PROPOSALS.read_text())
    staged = [item | {"reviewForm": item["proposedForm"]} for item in proposals]
    catalog = indexed_checks([*CHECKS, *staged])
    require(all(isinstance(item.get("reviewForm"), str) and item["reviewForm"].strip()
                for item in catalog if not item.get("retired")), "Each active or proposed question needs a form.")
    return [item for item in catalog if not item.get("retired")]


def _pairs(items):
    return [(a, b) for a, b in combinations(items, 2) if a["skill"] == b["skill"]]


def _identity():
    return fingerprint([candidate_fingerprint(), tool_digest(__file__)])


def _blank(items, identity):
    questions = [{"item": item["id"], "question": item["question"], "display": item["display"], "answer": None}
                 for item in items]
    pairs = [{"first": a["id"], "second": b["id"], "relationship": None} for a, b in _pairs(items)]
    return {"version": 1, "candidateSha256": identity, "reviewer": "", "questions": questions, "pairs": pairs}


def template():
    return _blank(curriculum(), _identity())


def _validate(form, blank):
    validate_header(form, blank)
    for group, field in (("questions", "answer"), ("pairs", "relationship")):
        rows = form[group]
        require(isinstance(rows, list) and len(rows) == len(blank[group]), f"Expected every row in {group}.")
        for i, (row, original) in enumerate(zip(rows, blank[group], strict=True), 1):
            # JSON distinguishes booleans, fractional numbers and integers in the permanent IDs.
            require(original_fields(row, original, (field,)), f"Restore the original {group} row {i} and its position.")
            value = row[field]
            if field == "answer":
                require(value == "revise" or type(value) is int and -999 <= value <= 999,
                        f"Enter an integer answer or revise for question {original['item']}.")
            else:
                require(value in ("parallel", "different", "revise"), f"Enter a relationship for pair row {i}.")


def _relationship(first, second):
    return "different" if is_transfer(first, second) else "parallel"


def _evaluate(form, items, identity, status):
    questions = []
    for row, item in zip(form["questions"], items, strict=True):
        answer = row["answer"]
        accepted = type(answer) is int and score_answer(str(answer), item) is True
        if answer != item["answer"] or not accepted:
            questions.append({"item": item["id"], "reviewed": answer, "catalogAnswer": item["answer"],
                              "scorerAccepted": accepted})
    pairs = []
    for row, (first, second) in zip(form["pairs"], _pairs(items), strict=True):
        forward, reverse = _relationship(first, second), _relationship(second, first)
        if row["relationship"] != forward or forward != reverse:
            pairs.append({**row, "firstToSecond": forward, "secondToFirst": reverse})
    require(identity == _identity(), "The candidate changed during the comparison.")
    return {"status": "blocked" if questions or pairs else status, "candidateSha256": identity,
            "questions": {"cases": len(items), "agree": len(items) - len(questions), "differences": questions},
            "pairs": {"cases": len(form["pairs"]), "agree": len(form["pairs"]) - len(pairs), "differences": pairs}}


def compare(form):
    identity = _identity()
    items = curriculum()
    _validate(form, _blank(items, identity))
    return _evaluate(form, items, identity, "reviewed cases agree") | {"reviewSha256": fingerprint(form)}


def baseline():
    identity = _identity()
    items = curriculum()
    require([item["id"] for item in items] == list(range(len(ANSWERS))),
            "Update the engineering examples for this curriculum.")
    form = _blank(items, identity)
    for row in form["questions"]:
        row["answer"] = ANSWERS[row["item"]]
    for row in form["pairs"]:
        row["relationship"] = "different" if (row["first"], row["second"]) in DIFFERENT_FORMS else "parallel"
    return _evaluate(form, items, identity, "engineering examples agree")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("template")
    commands.add_parser("baseline")
    commands.add_parser("compare").add_argument("review", type=Path)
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
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RuntimeError):
        result = {"status": "blocked", "reason": "Could not read the worksheet or curriculum."}
    print(json.dumps(result, indent=2))
    return int(result.get("status") == "blocked")


if __name__ == "__main__":
    raise SystemExit(main())
