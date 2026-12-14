import json
import platform
import subprocess
import sys
from xml.etree import ElementTree as ET

import pytest

from scripts import check_fast_results as check

MODEL = "gpt-realtime-2.1-mini"


def test_real_pytest_skip_fails_verification_despite_successful_runner_exit(tmp_path):
    case = tmp_path / "test_skipped.py"
    case.write_text("import pytest\n\ndef test_unavailable():\n    pytest.skip('fixture unavailable')\n")
    report = tmp_path / "pytest.xml"
    subprocess.run([sys.executable, "-m", "pytest", "-q", case.name, f"--junitxml={report}"],
                   cwd=tmp_path, check=True, capture_output=True)
    with pytest.raises(check.ReportError, match="skips"):
        check.counts(report, tmp_path / "unused.json")


@pytest.fixture
def reports():
    root = ET.Element("testsuites")
    suite = ET.SubElement(root, "testsuite", tests="2", errors="0", failures="0", skipped="0")
    for name in ("private-first", "private-second"):
        ET.SubElement(suite, "testcase", classname="private-module", name=name)
    case = {"fullName": "private-case", "status": "passed", "invocations": 1,
            "failureMessages": [], "failureDetails": [], "retryReasons": []}
    jest = {
        "success": True, "wasInterrupted": False, "snapshot": {"failure": False},
        "numPassedTestSuites": 1, "numTotalTestSuites": 1, "numPendingTestSuites": 0,
        "numFailedTestSuites": 0, "numRuntimeErrorTestSuites": 0, "numPassedTests": 1, "numTotalTests": 1,
        "numFailedTests": 0, "numPendingTests": 0, "numTodoTests": 0,
        "testResults": [{"name": "private-suite", "status": "passed", "message": "", "assertionResults": [case]}],
    }
    return root, jest


def run(tmp_path, root, jest):
    py, js = tmp_path / "private-python.xml", tmp_path / "private-jest.json"
    ET.ElementTree(root).write(py)
    js.write_text(json.dumps(jest))
    return check.main(["--pytest", str(py), "--jest", str(js), "--model", MODEL])


def test_reports_only_normalized_counts(tmp_path, reports, capsys):
    assert run(tmp_path, *reports) == 0
    output = capsys.readouterr()
    assert not output.err
    assert json.loads(output.out) == {"format": 1, "outcome": "passed", "model": MODEL, "python": platform.python_version(),
                                      "pytestTests": 2, "jestTests": 1, "jestSuites": 1}


@pytest.mark.parametrize("problem", ["empty", "zero", "wrong count", "root count", "failure", "error", "skipped",
                                      "suite failures", "duplicate", "missing total", "unknown suite", "missing name"])
def test_pytest_refuses_incomplete_collections(tmp_path, reports, problem, capsys):
    root, jest = reports
    suite = root[0]
    if problem == "empty":
        root.remove(suite)
    elif problem == "zero":
        suite.clear()
        suite.attrib.update(tests="0", errors="0", failures="0", skipped="0")
    elif problem == "wrong count":
        suite.set("tests", "1")
    elif problem == "root count":
        root.set("tests", "1")
    elif problem in ("failure", "error", "skipped"):
        ET.SubElement(suite[0], problem).text = "private-failure"
    elif problem == "suite failures":
        suite.set("failures", "1")
    elif problem == "duplicate":
        suite[1].set("name", suite[0].get("name"))
    elif problem == "missing total":
        del suite.attrib["skipped"]
    elif problem == "unknown suite":
        ET.SubElement(root, "private-suite")
    elif problem == "missing name":
        del suite[0].attrib["name"]
    assert run(tmp_path, root, jest) == 1
    output = capsys.readouterr()
    assert not output.out and output.err and "private" not in output.err


@pytest.mark.parametrize("field,value", [
    ("success", 1), ("wasInterrupted", True), ("snapshot", {"failure": True}), ("numTodoTests", 1),
    ("numTotalTests", 2), ("numPassedTests", True), ("numFailedTests", 1), ("numPendingTestSuites", 1),
    ("numRuntimeErrorTestSuites", 1), ("numTotalTestSuites", 0), ("testResults", []),
    ("testResults", None), ("numTotalTests", None),
])
def test_jest_counts_must_agree_with_individual_cases(tmp_path, reports, field, value, capsys):
    root, jest = reports
    jest[field] = value
    assert run(tmp_path, root, jest) == 1
    output = capsys.readouterr()
    assert not output.out and output.err and "private" not in output.err


@pytest.mark.parametrize("location,field,value", [
    ("suite", "message", "private-error"), ("suite", "status", "failed"), ("suite", "assertionResults", []),
    ("case", "invocations", 2), ("case", "status", "todo"), ("case", "status", "pending"),
    ("case", "failureMessages", ["private failure"]), ("case", "retryReasons", ["private reason"]),
    ("case", "fullName", ""),
])
def test_jest_failures_and_skips_cannot_hide_behind_passing_totals(tmp_path, reports, location, field, value, capsys):
    root, jest = reports
    suite = jest["testResults"][0]
    target = suite if location == "suite" else suite["assertionResults"][0]
    target[field] = value
    assert run(tmp_path, root, jest) == 1
    output = capsys.readouterr()
    assert not output.out and output.err and "private" not in output.err


@pytest.mark.parametrize("location", ["suite", "case"])
def test_jest_rejects_duplicate_results_even_if_totals_match(tmp_path, reports, location):
    root, jest = reports
    if location == "suite":
        jest["testResults"] *= 2
        jest["numPassedTestSuites"] = jest["numTotalTestSuites"] = 2
    else:
        jest["testResults"][0]["assertionResults"] *= 2
    jest["numPassedTests"] = jest["numTotalTests"] = 2
    assert run(tmp_path, root, jest) == 1


@pytest.mark.parametrize("mode", ["missing-xml", "bad-xml", "bad-json", "duplicate-json-field", "missing-json"])
def test_unreadable_or_ambiguous_reports_return_private_error(tmp_path, reports, mode, capsys):
    root, _ = reports
    py, js = tmp_path / "private-xml", tmp_path / "private-json"
    if mode != "missing-xml":
        ET.ElementTree(root).write(py)
    if mode == "bad-xml":
        py.write_text("private-xml-contents")
    if mode == "bad-json":
        js.write_text("private-json-contents")
    if mode == "duplicate-json-field":
        js.write_text('{"private-duplicate":1,"private-duplicate":2}')
    assert check.main(["--pytest", str(py), "--jest", str(js), "--model", MODEL]) == 1
    output = capsys.readouterr()
    assert not output.out and output.err and "private" not in output.err
