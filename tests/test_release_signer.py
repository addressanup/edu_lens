import hashlib
import json
import os
import subprocess
import sys
from subprocess import CompletedProcess

import pytest

from scripts import verification_report, verify_android_signer
from scripts.android_package import PACKAGE, Version
from scripts.local_server import ROOT


@pytest.mark.parametrize("prefix", ["Signer #{i}", "V2 Signer:"])
@pytest.mark.parametrize("code,subjects,digests,accepted", [
    (0, ["CN=Release Test"], ["1" * 64], True),
    (0, ["O=Android,CN=Android Debug,C=US"], ["1" * 64], False),
    (0, ["CN=Release Test"], ["2" * 64], False),
    (1, ["CN=Release Test"], ["1" * 64], False),
    (0, ["CN=Release Test", "CN=Other"], ["1" * 64, "2" * 64], False),
    (0, [], [], False),
])
def test_requires_verified_single_expected_release_signer(monkeypatch, tmp_path, prefix, code, subjects, digests, accepted):
    apk = tmp_path / "test.apk"
    output = "\n".join(
        f"{prefix.format(i=i)} certificate DN: {subject}\n{prefix.format(i=i)} certificate SHA-256 digest: {digest}"
        for i, (subject, digest) in enumerate(zip(subjects, digests, strict=True), 1))
    monkeypatch.setattr(verify_android_signer, "signer_in_sdk", lambda: "fixture-apksigner")

    def run(command, **_options):
        assert command == ["fixture-apksigner", "verify", "--print-certs", str(apk)]
        return CompletedProcess(command, code, output, "")

    monkeypatch.setattr(verify_android_signer.subprocess, "run", run)
    expected = ":".join(["11"] * 32)
    if accepted:
        assert verify_android_signer.verify(apk, expected) == "1" * 64
    else:
        with pytest.raises(ValueError):
            verify_android_signer.verify(apk, expected)


@pytest.mark.parametrize("wanted,actual,valid", [
    ("", "test-value", False), ("0", "0", False), ("000", "000", False),
    (" test-value", "test-value", False), ("test-value", "0", False),
    ("test-value", "outdated", False), ("test-value", "test-value", True),
])
def test_glasses_release_requires_both_exact_packaged_values(monkeypatch, tmp_path, wanted, actual, valid):
    monkeypatch.setenv("MWDAT_APPLICATION_ID", "123")
    monkeypatch.setenv("MWDAT_CLIENT_TOKEN", wanted)
    monkeypatch.setattr(verify_android_signer, "sdk_tool", lambda name: name)
    output = ('    resource 0x7f0f00c0 string/edulens_meta_app_id\n      () "123"\n'
              f'    resource 0x7f0f00c1 string/edulens_meta_client_token\n      () "{actual}"\n')
    monkeypatch.setattr(verify_android_signer.subprocess, "run", lambda *a, **kw: CompletedProcess(a, 0, output))
    if valid:
        verify_android_signer.verify_glasses(tmp_path / "test.apk")
    else:
        with pytest.raises(ValueError) as error:
            verify_android_signer.verify_glasses(tmp_path / "test.apk")
        assert "test-value" not in str(error.value)
        assert "outdated" not in str(error.value)


@pytest.fixture
def pair(tmp_path, monkeypatch):
    previous = tmp_path / "private-previous.apk"
    candidate = tmp_path / "private-candidate.apk"
    previous.write_bytes(b"synthetic previous")
    candidate.write_bytes(b"synthetic candidate")
    version = Version("1.4.0", 7)
    calls = []

    def verify(path, pin):
        assert pin == "a" * 64
        calls.append(path)
        return pin

    monkeypatch.setattr(verify_android_signer, "verify", verify)
    monkeypatch.setattr(verify_android_signer, "declared_version", lambda: version)
    monkeypatch.setattr(verify_android_signer, "packaged_version", lambda apk: version if apk == candidate else Version("1.4.0", 6))
    monkeypatch.setattr(verify_android_signer, "verify_glasses", lambda apk: {"meta": "local-resource"})
    monkeypatch.setattr(verify_android_signer, "verify_manifest", lambda apk, refs: calls.append(refs))
    monkeypatch.setattr(verify_android_signer, "verify_build_contents", lambda apk: calls.append(("catalog", apk)))
    monkeypatch.setattr(verification_report, "checkout", lambda: {"runner": "local", "workflowRevision": "b"*40,
                                                                 "runId": "13", "runAttempt": "1"})
    return candidate, previous, calls


@pytest.mark.parametrize("with_previous", [True, False])
@pytest.mark.parametrize("glasses", [True, False])
def test_new_signer_report_records_the_verified_pair_and_requested_checks(pair, tmp_path, capsys, with_previous, glasses):
    candidate, previous, calls = pair
    report = tmp_path / "signer.json"
    args = [str(candidate), "--expected-sha256", "a"*64, "--report", str(report)]
    if with_previous:
        args += ["--previous-apk", str(previous)]
    if glasses:
        args.append("--glasses")
    assert verify_android_signer.main(args) == 0
    assert calls == [candidate, {"meta": "local-resource"} if glasses else {}, ("catalog", candidate)] + (
        [previous] if with_previous else [])
    raw = report.read_text()
    streams = capsys.readouterr()
    for private in (str(tmp_path), "private-candidate", "private-previous", "local-resource"):
        assert private not in raw + streams.out + streams.err
    expected = {"format": 1, "environment": "apk", "stage": "complete", "outcome": "passed", "runner": "local",
                "workflowRevision": "b"*40, "runId": "13", "runAttempt": "1",
                "inputSha256": verification_report.inputs(ROOT / "mobile"), "package": PACKAGE,
                "version": "1.4.0", "versionCode": 7, "apkSha256": hashlib.sha256(candidate.read_bytes()).hexdigest(),
                "signerSha256": "a"*64, "glassesConfigurationVerified": glasses}
    if with_previous:
        expected.update(previousVersionCode=6, previousApkSha256=hashlib.sha256(previous.read_bytes()).hexdigest())
    assert json.loads(raw) == expected
    assert verify_android_signer.main(args) == 1 and report.read_text() == raw


@pytest.mark.parametrize("target", ["candidate", "previous"])
def test_report_rejects_either_apk_changing_during_inspection(pair, tmp_path, monkeypatch, capsys, target):
    candidate, previous, _ = pair
    changing = candidate if target == "candidate" else previous
    original = verify_android_signer.verify

    def replace(path, pin):
        if path == changing:
            path.write_bytes(b"changed APK")
        return original(path, pin)

    monkeypatch.setattr(verify_android_signer, "verify", replace)
    report = tmp_path / "failed.json"
    assert verify_android_signer.main([str(candidate), "--previous-apk", str(previous),
                                       "--expected-sha256", "a"*64, "--glasses", "--report", str(report)]) == 1
    result = json.loads(report.read_text())
    assert result["stage"] == "apk" and result["outcome"] == "failed"
    assert not {"apkSha256", "signerSha256", "glassesConfigurationVerified", "previousApkSha256", "previousVersionCode"} & result.keys()
    assert str(tmp_path) not in capsys.readouterr().err + report.read_text()


@pytest.mark.parametrize("report_requested", [True, False])
def test_signer_diagnostic_keeps_private_sdk_data_out_of_output(pair, tmp_path, monkeypatch, capsys, report_requested):
    def failure(*_args, **_kwargs):
        raise ValueError("PRIVATE-SDK-TOKEN")

    candidate, _, _ = pair
    monkeypatch.setattr(verify_android_signer, "verify_manifest", failure)
    args = [str(candidate), "--expected-sha256", "a"*64]
    report = tmp_path / "failed.json"
    if report_requested:
        assert verify_android_signer.main([*args, "--report", str(report)]) == 1
    else:
        with pytest.raises(SystemExit, match="1"):
            verify_android_signer.main(args)
    streams = capsys.readouterr()
    output = streams.out + streams.err + (report.read_text() if report_requested else "")
    assert "PRIVATE-SDK-TOKEN" not in output and str(tmp_path) not in output


@pytest.mark.parametrize("entry", [["-m", "scripts.verify_android_signer"], ["scripts/verify_android_signer.py"]])
def test_both_cli_entry_points_write_a_sanitized_failed_report_for_an_unreadable_apk(tmp_path, entry):
    report = tmp_path / "failed.json"
    result = subprocess.run([sys.executable, *entry, str(tmp_path / "private-missing.apk"), "--report", str(report)],
                            cwd=ROOT, env=os.environ | {"EDULENS_LOCAL_RUN": "", "GITHUB_ACTIONS": "false"},
                            capture_output=True, text=True, check=False)
    assert result.returncode == 1
    document = json.loads(report.read_text())
    assert (document["environment"], document["stage"], document["outcome"]) == ("apk", "apk", "failed")
    assert "private-missing.apk" not in result.stderr + result.stdout + report.read_text()


def test_original_signer_cli_preserves_its_text_receipt_without_a_report(pair, capsys):
    candidate, previous, _ = pair
    assert verify_android_signer.main([str(candidate), "--expected-sha256", "a" * 64,
                                       "--previous-apk", str(previous)]) == 0
    streams = capsys.readouterr()
    assert not streams.err
    assert streams.out.splitlines() == [
        "Verified distribution signer SHA-256 " + "a" * 64,
        "EduLens 1.4.0 (code 7)",
        "APK SHA-256 " + hashlib.sha256(candidate.read_bytes()).hexdigest(),
    ]
