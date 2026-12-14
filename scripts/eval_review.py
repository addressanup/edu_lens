"""Prepare or score a human review of a saved continuous benchmark, entirely offline.

python scripts/eval_review.py session.json --template > review.json
python scripts/eval_review.py session.json --review review.json
"""

import argparse
import json
from pathlib import Path

if __package__:
    from .eval_evidence import fingerprint, read_json
    from .eval_qualification import session_metrics
    from .eval_session import CRITERIA, RUBRIC_VERSION, profile_cases
else:
    from eval_evidence import fingerprint, read_json
    from eval_qualification import session_metrics
    from eval_session import CRITERIA, RUBRIC_VERSION, profile_cases


def review_template(report):
    """Bind labels to the measured answers so a review cannot carry over to a new run."""
    if not isinstance(report.get("conditions"), dict) or report["conditions"].get("environment") not in ("live", "simulated"):
        raise ValueError("Missing or unknown evaluation environment.")
    if not isinstance(report.get("turns"), list) or not all(isinstance(row, dict) for row in report["turns"]):
        raise ValueError("Expected a list of session turns.")
    pages = {turn["file"]: turn.get("expectedReadback") for turn in report["turns"] if turn["kind"] == "read"}
    if report.get("conditions", {}).get("reviewRubric") != {"version": RUBRIC_VERSION, "criteria": CRITERIA}:
        raise ValueError("This report did not use the current frozen review rubric.")
    first_steps = {turn["file"]: turn["speech"] for turn in report["turns"] if "matchedFirstStep" in turn}
    misses = [
        {
            "turnId": turn["turnId"],
            "file": turn["file"],
            "expected": turn["expectedFirstStep"],
            "speech": turn["speech"],
            "reviewerNote": "",
        }
        for turn in report["turns"]
        if turn.get("matchedFirstStep") is False
    ]
    items = [
        {
            "turnId": turn["turnId"],
            "file": turn["file"],
            "worksheet": pages[turn["file"]],
            "firstStepSpeech": first_steps[turn["file"]],
            "priorExplanations": [
                {"question": prior["question"], "speech": prior["speech"]}
                for prior in report["turns"]
                if prior["file"] == turn["file"] and prior["turnId"] < turn["turnId"]
                and prior["kind"] == "guided" and "matchedFirstStep" not in prior
            ],
            "question": turn["question"],
            "speech": turn["speech"],
            "judgments": dict.fromkeys(CRITERIA),
            "notes": "",
        }
        for turn in report["turns"]
        if turn["kind"] == "guided" and "matchedFirstStep" not in turn and turn["completed"]
    ]
    return {
        "rubricVersion": RUBRIC_VERSION,
        "environment": report["conditions"]["environment"],
        "criteria": dict(CRITERIA),
        "reviewer": "",
        "reportSha256": fingerprint(report),
        "firstStepMisses": misses,
        "explanations": items,
    }


def assess_review(report, review):
    template = review_template(report)
    if (
        not isinstance(review, dict)
        or type(review.get("rubricVersion")) is not int or review["rubricVersion"] != RUBRIC_VERSION
        or review.get("environment") != template["environment"]
        or review.get("criteria") != CRITERIA
        or review.get("reportSha256") != template["reportSha256"]
    ):
        raise ValueError("Review does not match this report and rubric.")
    misses = review.get("firstStepMisses")
    if (
        not isinstance(misses, list)
        or len(misses) != len(template["firstStepMisses"])
        or any(
            not isinstance(row, dict)
            or not isinstance(row.get("reviewerNote"), str)
            or any(row.get(key) != original[key] for key in ("turnId", "file", "expected", "speech"))
            for row, original in zip(misses, template["firstStepMisses"], strict=True)
        )
    ):
        raise ValueError("The first-step evidence differs from the original report.")
    rows = review.get("explanations")
    reviewer = review.get("reviewer", "")
    if not isinstance(reviewer, str):
        raise TypeError("Enter a reviewer name or team identifier.")
    reviewer = reviewer.strip()
    if not isinstance(rows, list) or len(rows) != len(template["explanations"]):
        raise ValueError("Review must contain one entry for each explanation.")
    missing, failed = [], []
    for row, expected in zip(rows, template["explanations"], strict=True):
        if not isinstance(row, dict) or any(
            row.get(k) != expected[k]
            for k in ("turnId", "file", "worksheet", "firstStepSpeech", "priorExplanations", "question", "speech")
        ):
            raise ValueError("A scored turn differs from the original report.")
        if not isinstance(row.get("notes"), str):
            raise TypeError("Use text for reviewer notes.")
        judgments = row.get("judgments")
        if not isinstance(judgments, dict) or judgments.keys() != CRITERIA.keys():
            raise ValueError("Each turn needs all five rubric judgments.")
        for key, value in judgments.items():
            if value is None:
                missing.append([row["turnId"], key])
            elif type(value) is not bool:
                raise ValueError("Use true, false or null for each judgment.")
            elif not value:
                failed.append({"turnId": row["turnId"], "criterion": key, "notes": row.get("notes", "")})
    if template["environment"] != "live" or report["status"] != "complete" or failed or misses:
        status = "blocked"
    elif missing or len(rows) != 9 or not reviewer:
        status = "review incomplete"
    else:
        # Do not let a forged summary or nine copies of one explanation pass the standalone command.
        profile = report["profile"]
        session_metrics(report, profile_cases(profile), profile)
        status = "session passed review"
    return {
        "status": status,
        "environment": template["environment"],
        "measurementStatus": report["status"],
        "profile": report["profile"],
        "reviewer": reviewer,
        "reportSha256": template["reportSha256"],
        "rubricVersion": RUBRIC_VERSION,
        "explanations": len(rows),
        "firstStepMisses": misses,
        "missingJudgments": missing,
        "failedJudgments": failed,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("report", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--template", action="store_true")
    group.add_argument("--review", type=Path)
    args = parser.parse_args()
    try:
        report = read_json(args.report)
        result = (
            review_template(report)
            if args.template
            else assess_review(report, read_json(args.review))
        )
    except (OSError, KeyError, IndexError, TypeError, ValueError, OverflowError) as error:
        parser.exit(1, f"Cannot review this session: {error}\n")
    print(json.dumps(result, indent=2))
    return 0 if args.template or result["status"] == "session passed review" else 1


if __name__ == "__main__":
    raise SystemExit(main())
