"""Shared input and privacy contract for the three independent offline reviews."""

import hashlib
from pathlib import Path

from . import verification_report, worksheet_assets
from .eval_evidence import fingerprint


class ReviewError(ValueError):
    """A fixed, operator-facing diagnostic without worksheet values or file paths."""


def require(condition, message):
    if not condition:
        raise ReviewError(message)


def read_review(path):
    """Use the same bounded, strict JSON reader and size limit as the pilot gate."""
    try:
        return verification_report.read_job(path, {}, limit=1024 * 1024)
    except (OSError, ValueError, RecursionError):
        raise ReviewError("Could not read the worksheet. Use a regular JSON file up to 1 MiB.") from None


def tool_digest(module):
    # A reviewer can see a changed rubric or a different mapping of labels to
    # judgments even if the Python comparison itself is unchanged.
    files = (module, __file__, verification_report.__file__, Path(__file__).with_name("review_worksheet.py"),
             worksheet_assets.__file__, worksheet_assets.ASSETS / "review.html",
             *(worksheet_assets.ASSETS / script for script in worksheet_assets.REVIEW_SCRIPTS))
    return fingerprint([hashlib.sha256(Path(file).read_bytes()).hexdigest() for file in files])


def valid_text(value, limit=None):
    if type(value) is not str or not value.strip() or (limit is not None and len(value) > limit):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def original_fields(row, original, editable):
    """Match all keys and each fixed scalar, including its JSON type."""
    return (type(row) is dict and row.keys() == original.keys()
            and all(type(row[key]) is type(value) and row[key] == value
                    for key, value in original.items() if key not in editable))


def validate_header(form, blank, reviewer_limit=None):
    require(type(form) is dict and form.keys() == blank.keys()
            and type(form["version"]) is int and form["version"] == blank["version"]
            and type(form["candidateSha256"]) is str and form["candidateSha256"] == blank["candidateSha256"],
            "Prepare a new worksheet for this candidate.")
    require(valid_text(form["reviewer"], reviewer_limit), "Enter a reviewer team identifier.")
