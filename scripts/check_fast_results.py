"""Check pytest JUnit XML and Jest JSON from one fast verification run."""

import argparse
import json
import platform
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


class ReportError(ValueError):
    """Fixed diagnostics keep paths, test names and captured output out of the summary."""


def _require(condition, message):
    if not condition:
        raise ReportError(message)


def _pytest_count(path):
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError, ValueError, LookupError):
        raise ReportError("Could not read the pytest JUnit XML report.") from None
    suites = list(root) if root.tag == "testsuites" else [root]
    _require(suites and all(suite.tag == "testsuite" for suite in suites), "Expected a nonempty pytest suite report.")
    identities = set()
    for suite in suites:
        cases = suite.findall("testcase")
        _require(cases and suite.get("tests") == str(len(cases)), "Pytest suite and case counts disagree.")
        _require(all(suite.get(key) == "0" for key in ("errors", "failures", "skipped")),
                 "Pytest reported errors, failures, skips or incomplete totals.")
        _require(all(child.tag in {"testcase", "properties"} for child in suite), "Unexpected pytest suite element.")
        for case in cases:
            _require(all(child.tag in {"properties", "system-out", "system-err"} for child in case),
                     "Pytest reported a case that did not pass.")
            identity = (case.get("classname"), case.get("name"))
            _require(all(identity) and identity not in identities, "Missing or repeated pytest case identity.")
            identities.add(identity)
    if root.tag == "testsuites":
        expected = {"tests": str(len(identities)), "errors": "0", "failures": "0", "skipped": "0"}
        _require(all(root.get(key, value) == value for key, value in expected.items()),
                 "Pytest aggregate and case counts disagree.")
    return len(identities)


def _unique_fields(pairs):
    record = dict(pairs)
    _require(len(record) == len(pairs), "Repeated field in the Jest JSON report.")
    return record


def _jest_counts(path):
    try:
        with path.open(encoding="utf-8") as report:
            result = json.load(report, object_pairs_hook=_unique_fields)
    except ReportError:
        raise
    except (OSError, ValueError, RecursionError):
        raise ReportError("Could not read the Jest JSON report.") from None
    _require(isinstance(result, dict) and result.get("success") is True and result.get("wasInterrupted") is False,
             "Jest did not report a completed, successful run.")
    snapshot = result.get("snapshot")
    _require(isinstance(snapshot, dict) and snapshot.get("failure") is False, "Incomplete or failed Jest snapshots.")
    suites = result.get("testResults")
    _require(isinstance(suites, list) and suites, "Expected at least one Jest suite.")
    seen = set()
    total = 0
    for suite in suites:
        _require(isinstance(suite, dict) and suite.get("status") == "passed" and suite.get("message") == "",
                 "A Jest suite was incomplete or did not pass.")
        name = suite.get("name")
        _require(isinstance(name, str) and name and name not in seen, "Missing or repeated Jest suite identity.")
        seen.add(name)
        cases = suite.get("assertionResults")
        _require(isinstance(cases, list) and cases, "A Jest suite did not report any tests.")
        names = set()
        for case in cases:
            _require(isinstance(case, dict) and case.get("status") == "passed"
                     and case.get("failureMessages") == [] and case.get("failureDetails") == []
                     and case.get("retryReasons") == [] and type(case.get("invocations")) is int
                     and case["invocations"] == 1, "A Jest test was incomplete, retried or did not pass.")
            name = case.get("fullName")
            _require(isinstance(name, str) and name and name not in names, "Missing or repeated Jest test identity.")
            names.add(name)
        total += len(names)
    expected = {
        "numPassedTestSuites": len(suites), "numTotalTestSuites": len(suites),
        "numPassedTests": total, "numTotalTests": total, "numFailedTests": 0,
        "numFailedTestSuites": 0, "numPendingTestSuites": 0, "numPendingTests": 0,
        "numRuntimeErrorTestSuites": 0, "numTodoTests": 0,
    }
    _require(all(type(result.get(key)) is int and result[key] == value for key, value in expected.items()),
             "Jest aggregate counts disagree with the passing cases or suites.")
    return total, len(suites)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid verification arguments. Use --help for the required inputs.\n")


def counts(pytest_path, jest_path):
    python = _pytest_count(pytest_path)
    jest, suites = _jest_counts(jest_path)
    return {"pytestTests": python, "jestTests": jest, "jestSuites": suites}


def main(argv=None):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--pytest", type=Path, required=True, help="pytest --junitxml output")
    parser.add_argument("--jest", type=Path, required=True, help="jest --json --outputFile output")
    parser.add_argument("--model", required=True, choices=("gpt-realtime-2.1", "gpt-realtime-2.1-mini"))
    args = parser.parse_args(argv)
    try:
        totals = counts(args.pytest, args.jest)
    except ReportError as error:
        print(error, file=sys.stderr)
        return 1
    print(json.dumps({"format": 1, "outcome": "passed", "python": platform.python_version(), "model": args.model, **totals},
                     separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
