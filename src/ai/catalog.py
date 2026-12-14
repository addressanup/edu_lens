"""Exercise IDs are permanent, including the original Android 1.4.0 IDs 0 through 14."""
import json
from pathlib import Path

_DIRECTORY = Path(__file__).resolve().parents[2] / "data/curriculum/practice"
PRACTICE = json.loads((_DIRECTORY / "school_practice.json").read_text())


def indexed_checks(items):
    """Append new IDs and mark obsolete items retired, keeping their historic display."""
    if any(type(item.get("id")) is not int for item in items):
        raise ValueError("Every exercise must have an integer ID")
    ordered = sorted(items, key=lambda item: item["id"])
    if len(ordered) < 15 or any(item["id"] != i for i, item in enumerate(ordered)):
        raise ValueError("Exercise IDs must be unique and consecutive. Retain retired exercises.")
    return ordered


def attach_review_forms(checks, groups):
    """Attach curriculum descriptions independently of difficulty bands or solution numbers."""
    forms = {}
    for skill, descriptions in groups.items():
        for form, ids in descriptions.items():
            for item in ids:
                if type(item) is not int or not 0 <= item < len(checks) or checks[item]["skill"] != skill or item in forms:
                    raise ValueError("Review form has an invalid or repeated exercise ID")
                forms[item] = form
    if any(check["id"] not in forms for check in checks if not check.get("retired")):
        raise ValueError("Every active exercise needs a review form")
    return [check | {"reviewForm": forms.get(check["id"])} for check in checks]


# Proposed exercises stay outside the published catalog until supported clients share their IDs.
CHECKS = attach_review_forms(
    indexed_checks(json.loads((_DIRECTORY / "fraction_checks.json").read_text())),
    json.loads((_DIRECTORY / "review_forms.json").read_text()),
)
