from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from scripts import android_checks as checks


def status(case, code, suite="PhoneStandTest"):
    return (f"INSTRUMENTATION_STATUS: class=ai.edulens.glasses.{suite}\n"
            f"INSTRUMENTATION_STATUS: test={case}\nINSTRUMENTATION_STATUS_CODE: {code}\n")


SUCCESS = status("phone", 1) + status("phone", 0)
END = "INSTRUMENTATION_CODE: -1\n"


def test_accepts_exact_test_lifecycle():
    checks.check_results(SUCCESS + END, "PhoneStandTest")


@pytest.mark.parametrize("output", [
    END, SUCCESS, SUCCESS + END + END, SUCCESS + SUCCESS + END, status("phone", 1) + END,
    SUCCESS.replace("PhoneStandTest", "WrongClass") + END,
    status("phone", 0) + status("phone", 1) + END,
    status("phone", 1) + status("another", 0) + END,
    *[status("phone", 1) + status("phone", code) + END for code in [-1, -2, -3, -4, 2]],
])
def test_fails_missing_skipped_failed_or_repeated_results(output):
    with pytest.raises(RuntimeError):
        checks.check_results(output, "PhoneStandTest")


def lint(folder, summary, issues=()):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "lint-results-debug.txt").write_text(summary)
    root = ET.Element("issues")
    for severity, name, file in issues:
        issue = ET.SubElement(root, "issue", severity=severity, id=name)
        ET.SubElement(issue, "location", file=file)
    ET.ElementTree(root).write(folder / "lint-results-debug.xml")


KNOWN = ("Warning", "GradleDependency", "build.gradle")


@pytest.mark.parametrize("summary,issues", [
    ("unrecognized", []), ("1 error, 0 warnings", []), ("0 errors, 1 warning", []),
    ("0 errors, 1 warning", [("Warning", "NewRule", "Journal.kt")]),
    ("0 errors, 1 warning", [("Warning", "UseKtx", "Journal.kt")]),
    ("0 errors, 0 warnings", [("Fatal", "Crash", "Journal.kt")]),
    ("0 errors, 2 warnings", [KNOWN, KNOWN]),
    ("0 errors, 1 warning", [KNOWN]), ("No issues found.", [KNOWN]),
    ("No issues found.", [("Unknown", "Rule", "build.gradle")]),
])
def test_fails_unknown_inconsistent_or_regressed_lint(tmp_path, summary, issues):
    lint(tmp_path, summary, issues)
    with pytest.raises(RuntimeError):
        checks.check_lint(tmp_path)


@pytest.mark.parametrize("phone_only", [False, True])
def test_checks_reports_and_both_artifacts_before_install(tmp_path, monkeypatch, phone_only):
    calls = []
    emulator = SimpleNamespace(run=lambda *args, **kw: calls.append(args) or "Success")
    native = tmp_path / checks.NATIVE
    with pytest.raises(FileNotFoundError):
        checks.check_build(tmp_path, emulator, True)
    lint(native / "reports", "No issues found.")
    apk = tmp_path / "android/app/build/outputs/apk/release/app-release.apk"
    apk.parent.mkdir(parents=True)
    apk.touch()
    with pytest.raises(RuntimeError, match="Release APK"):
        checks.check_build(tmp_path, emulator, True)
    apk.write_bytes(b"release")
    with pytest.raises(RuntimeError, match="Test APK"):
        checks.check_build(tmp_path, emulator, True)
    assert not calls
    test_apk = native / "outputs/apk/androidTest/debug/edulens-glasses-debug-androidTest.apk"
    test_apk.parent.mkdir(parents=True)
    test_apk.write_bytes(b"test")
    inspected = []
    monkeypatch.setattr(checks, "packaged_version", lambda file, package: inspected.append((file, package)))
    counts = {"reportItems": 15, "practiceTopics": 3}

    def validate(path, *, instrumentation=False):
        inspected.append((path, instrumentation))
        return counts

    monkeypatch.setattr(checks, "verify_build_contents", validate)
    assert checks.check_build(tmp_path, emulator, True, phone_only=phone_only) == counts
    assert inspected == [(apk, checks.PHONE_PACKAGE if phone_only else checks.PACKAGE), (apk, False), (test_apk, True)]
    assert calls == [("install", "-t", "-r", str(test_apk))]


@pytest.mark.parametrize("bad", ["release", "instrumentation", "different-totals"])
def test_catalogs_are_checked_in_both_apks_before_installation(tmp_path, monkeypatch, bad):
    lint(tmp_path / checks.NATIVE / "reports", "No issues found.")
    for target in (checks.RELEASE_APK, checks.TEST_APK):
        (tmp_path / target).parent.mkdir(parents=True)
        (tmp_path / target).write_bytes(b"synthetic")
    monkeypatch.setattr(checks, "packaged_version", lambda *_a, **_kw: None)

    def verify(path, *, instrumentation=False):
        assert path == tmp_path / (checks.TEST_APK if instrumentation else checks.RELEASE_APK)
        if bad == ("instrumentation" if instrumentation else "release"):
            raise ValueError("Unexpected curriculum asset.")
        return {"reportItems": 15 + int(instrumentation), "practiceTopics": 15}

    monkeypatch.setattr(checks, "verify_build_contents", verify)
    device = SimpleNamespace(run=lambda *_a, **_kw: pytest.fail("Invalid build reached adb"))
    with pytest.raises((ValueError, RuntimeError), match="asset|catalog"):
        checks.check_build(tmp_path, device, True)
