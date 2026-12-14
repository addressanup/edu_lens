"""Compare saved attempts for the two tutor models offline, including earlier failures."""

import argparse
import json
import math
from pathlib import Path

if __package__:
    from . import eval_candidate as candidate
    from . import eval_evidence as evidence
    from .eval_qualification import amount, require
else:
    import eval_candidate as candidate
    import eval_evidence as evidence
    from eval_qualification import amount, require


def compare(directory, *, rehearsal=False):
    """Show every attempt. Never silently replace a failed retry with a better run."""
    environment = "simulated" if rehearsal else "live"
    expected = "rehearsal complete" if rehearsal else "qualified"
    revision = evidence.candidate_fingerprint()
    attempts, errors, seen = [], [], set()
    by_model = {model: [] for model in sorted(candidate.RATES)}
    for folder in sorted(directory.iterdir()):
        if folder.is_file() and not folder.is_symlink():
            continue  # A comparison report can sit beside the attempt directories.
        row = {"directory": folder.name, "status": "blocked"}
        attempts.append(row)
        try:
            require(folder.is_dir() and not folder.is_symlink(), "Expected a separate directory for each attempt.")
            record = evidence.read_json(folder / "measurement.json")
            model = record["model"]
            require(model in by_model and record.get("environment") == environment, "Unexpected model or environment.")
            run_id = record["runId"]
            require(isinstance(run_id, str) and run_id and run_id not in seen, "Missing or repeated run identifier.")
            seen.add(run_id)
            require(amount(record["pricedPortionUsd"]), "Invalid spend.")
            row.update(model=model, runId=run_id, measurementStatus=record["status"], startedUtc=record["startedUtc"],
                       usageComplete=False, pricedPortionUsd=record["pricedPortionUsd"])
            candidate._timestamp(row["startedUtc"])
            by_model[model].append(row)
            require(record["evaluatorAndTutorSha256"] == revision, "Attempt uses a different candidate.")
            reconstructed, row["issues"] = candidate.attempt_history(folder, record)
            if any(item["issue"] == "review" for item in row["issues"]):
                errors.append(f"{folder.name} includes a failed human judgment.")
            if reconstructed != record["pricedPortionUsd"]:
                row.update(recordedUsd=record["pricedPortionUsd"], pricedPortionUsd=reconstructed)
                raise ValueError("The saved bill disagrees with this attempt's call receipts.")
            row["usageComplete"] = True
            result = candidate.replay(folder, model, rehearsal=rehearsal)
            require(result.get("measurementSha256") == evidence.fingerprint(record), "Incomplete or changing measurement.")
            row.update(status=result["status"], workloads=result["workloads"], finishedUtc=result["finishedUtc"],
                       measurementSha256=result["measurementSha256"], blockingReasons=result["blockingReasons"])
        except candidate.INVALID_DATA as error:
            row["blockingReasons"] = [str(error) if isinstance(error, ValueError) else "Missing or invalid evidence."]
            errors.append(f"{folder.name} could not be verified.")
    summary = {}
    for model, rows in by_model.items():
        rows.sort(key=lambda item: item["startedUtc"])
        if not rows:
            errors.append(f"No {environment} attempt for {model}.")
            continue
        if len({row["startedUtc"] for row in rows}) != len(rows):
            errors.append(f"Ambiguous attempt order for {model}.")
        if rows[-1]["status"] != expected:
            errors.append(f"The latest attempt for {model} is blocked.")
        if not all(row["usageComplete"] for row in rows):
            errors.append(f"Usage is incomplete for {model}.")
        summary[model] = {"attempts": len(rows), "blockedAttempts": sum(row["status"] == "blocked" for row in rows),
                          "latestRunId": rows[-1]["runId"], "latestStatus": rows[-1]["status"],
                          "usageComplete": all(row["usageComplete"] for row in rows),
                          "pricedPortionUsd": round(math.fsum(row["pricedPortionUsd"] for row in rows), 9)}
    status = "blocked" if errors else ("rehearsal only" if rehearsal else "compared")
    return {"status": status, "environment": environment, "evaluatorAndTutorSha256": revision,
            "models": summary, "attempts": attempts, "blockingReasons": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Parent directory containing one subdirectory per attempt")
    parser.add_argument("--rehearsal", action="store_true", help="Only compare scripted, simulated data")
    args = parser.parse_args()
    try:
        result = compare(args.directory, rehearsal=args.rehearsal)
    except candidate.INVALID_DATA:
        result = {"status": "blocked", "blockingReasons": ["Cannot read the attempt collection."]}
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(result["status"] == "blocked")


if __name__ == "__main__":
    raise SystemExit(main())
