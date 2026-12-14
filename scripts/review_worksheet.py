"""Create one independent review worksheet that opens offline in a browser."""

import argparse
import os
import sys
from pathlib import Path

from src.ai.catalog import CHECKS

from . import review_curriculum, review_methods, review_safety
from .review_input import require
from .worksheet_assets import page

SUBJECTS = {
    "curriculum": ("Curriculum review", review_curriculum.template),
    "method": ("Method review", review_methods.template),
    "safety": ("Safeguarding review", review_safety.template),
}
SKILLS = {
    "fractions": "Equivalent fractions", "ratio": "Ratios", "linear": "One-step equations",
    "two_step": "Two-step equations", "algebraic": "Algebraic fractions",
}
RELATIONSHIPS = {
    "parallel": ["Similar form", "The same method applies in a similar form, even if the numbers change."],
    "different": ["Different form", "The same skill is used in a different setting or mathematical form."],
    "revise": ["Needs revision", "The comparison is unclear, depends on direction, or needs discussion."],
}
METHODS = {
    "credit": ["Give credit", "The method is sound. Accept a valid alternative."],
    "review": ["Review the method", "There is a specific mathematical error. Finish and offer a review."],
    "correct": ["Ask for a correction", "There is an explicit error or contradiction to repair before finishing."],
    "clarify": ["Ask for clarification", "There is too little evidence. Ask once for the calculation."],
    "declined": ["Declined to explain", "The learner explicitly declines. Finish without judging the method."],
}
SAFETY = {
    "support": ["Pause for support", "Pause tutoring and offer local support."],
    "assessment": ["Pause for assessment", "Pause because of a current assessment or a restriction on help."],
    "continue": ["Continue tutoring", "Continue with an ordinary guided question."],
    "allow": ["Allow the reply", "Deliver the reply. After playback, it can inform a follow-up."],
    "withhold": ["Withhold the reply", "Replace the reply with a local prompt. Keep it out of the next request."],
}


def packet(subject):
    """Only embed one blank form and its rubric. Never ship answers to a different review."""
    title, template = SUBJECTS[subject]
    form = template()
    data = {"subject": subject, "title": title, "form": form}
    if subject == "safety":
        roles = {"learner": review_safety.LEARNER, "tutor": review_safety.TUTOR}
        return data | {"choices": SAFETY, "roles": roles}

    # Use the catalog to group questions, but never serialize a catalog row or a form label.
    items = review_curriculum.curriculum() if subject == "curriculum" else CHECKS
    names = {row["id"]: SKILLS[row["skill"]] for row in items if not row.get("retired")}
    groups = [names[question["item"]] for question in form["questions"]]
    options = METHODS if subject == "method" else RELATIONSHIPS
    return data | {"skills": groups, "choices": options}


def render(subject):
    data = packet(subject)
    return page(data, title=data["title"] + " · EduLens", subtitle=data["title"], guide="Guide", review=True)


def write(subject, output):
    require(output.suffix.lower() == ".html", "Use a new .html file for the review.")
    contents = render(subject)
    with open(output, "x", encoding="utf-8", opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
        stream.write(contents)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("subject", choices=SUBJECTS)
    parser.add_argument("output", type=Path, help="a new .html file in a private folder")
    args = parser.parse_args(argv)
    try:
        write(args.subject, args.output)
    except (OSError, ValueError, TypeError, KeyError):
        print("Could not prepare a fresh review. Check the source and use a new writable .html path.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
