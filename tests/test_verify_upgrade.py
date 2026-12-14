"""Prove the offline cross-check catches stale, mixed and incomplete upgrade evidence."""

import hashlib
import json

import pytest

from scripts import verify_upgrade as gate
from scripts.android_package import PACKAGE, PHONE_PACKAGE

CERT = "ab" * 32


@pytest.fixture
def evidence(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("EDULENS_LOCAL_RUN", raising=False)
    monkeypatch.setenv("EDULENS_RELEASE_CERT_SHA256", CERT)
    directory = tmp_path / "evidence"
    directory.mkdir()
    common = {"format": 1, "package": PACKAGE, "stage": "complete", "outcome": "passed",
              "runner": "local", "runId": "938", "runAttempt": "1", "glassesConfigurationVerified": True,
              "inputSha256": {"package-lock.json": "1" * 64, "constraints.txt": "2" * 64, "build.gradle": "3" * 64}}

    def save(name, data):
        (directory / f"{name}.json").write_text(json.dumps(data))

    builds, prior = {}, {}
    for code, role in enumerate(("previous", "candidate", "recovery"), 6):
        digest = str(code) * 64
        builds[role] = {"version": "1.4.0", "versionCode": code, "signerSha256": CERT, "apkSha256": digest}
        save(role, common | {"environment": "apk", "workflowRevision": str(code) * 40} | builds[role] | prior)
        prior = {"previousApkSha256": digest, "previousVersionCode": code}
    save("installed", {"format": 1, "scope": "selected-device-current-user", "signer": "matched-reference-apk",
                       "signerHistory": "unverified", "comparison": "higher", "candidateCode": 7,
                       "packages": {PACKAGE: {"state": "installed", "versionCode": 6},
                                    PHONE_PACKAGE: {"state": "absent"}},
                       "previousApk": {"comparison": "exact-match", "package": PACKAGE, "versionCode": 6,
                                       "apkSha256": "6" * 64, "signerSha256": CERT}})
    interrupted = {"format": 4, "full": False, "postedFlags": 1, "responseBytes": 307, "deliveredBytes": 153}
    save("rehearsal", common | {
        "environment": "emulator", "androidApi": 35, "abi": "arm64-v8a", "workflowRevision": "6" * 40,
        "syntheticRecords": True, "builds": builds, "pendingAfterUpgrade": 4, "candidateReconnects": 2,
        "pendingAfterRecoveryInstall": 1, "recoveryReconnects": 2,
        "candidateCut": interrupted | {"postedEntries": 2, "postedDeletes": 1, "postedProfile": True,
                                        "profileAccepted": True},
        "recoveryCut": interrupted | {"postedEntries": 1, "postedDeletes": 0, "postedProfile": False,
                                       "profileAccepted": False},
        "databaseRecovery": {"outcome": "passed", "migrationStartsCompared": 2, "staleBackupRejected": True,
                             "sourcesPreserved": True, "reports": 3, "flagged": 1, "deletions": 1,
                             "preferences": 1, "receipts": 1, "cursors": 3, "changedReportsReconciled": 3,
                             "restoreMs": 1.8, "reconcileAndVerifyMs": 7},
        "finalDatabase": {"outcome": "passed", "cursors": 4, "receipts": 1, "changedReports": 1},
        "finalState": {"reports": 3, "flagged": 2, "deleted": 1, "profileRevision": 1,
                       "pending": 0, "recoveryCursorAdvance": 1},
    })
    return directory


def test_rechecks_every_input_offline_and_retains_only_public_summary(evidence, monkeypatch):
    monkeypatch.delenv("EDULENS_RELEASE_CERT_SHA256")
    result = evidence.parent / "result.json"
    assert gate.main([str(evidence), "--report", str(result), "--expected-sha256", ":".join(["AB"] * 32)]) == 0
    summary = json.loads(result.read_text())
    assert summary["outcome"] == "passed"
    assert summary["scope"] == "synthetic-emulator-rehearsal"
    assert summary["signerHistory"] == "unverified"
    assert summary["evidenceSha256"] == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in evidence.iterdir()}
    assert summary["builds"]["recovery"]["versionCode"] == 8
    assert summary["revisions"]["candidate"] == "7" * 40
    assert summary["revisions"]["rehearsal"] == "6" * 40
    assert summary["finalState"]["pending"] == 0


@pytest.mark.parametrize(("name", "field", "value"), [
    ("previous", "previousApkSha256", "1" * 64), ("previous", "package", PHONE_PACKAGE),
    ("previous", "versionCode", True), ("previous", "workflowRevision", "private-data"),
    ("previous", "inputSha256", {}), ("candidate", "previousVersionCode", 5),
    ("candidate", "apkSha256", "6" * 64), ("candidate", "versionCode", 6),
    ("candidate", "version", "1.5"), ("candidate", "glassesConfigurationVerified", False),
    ("candidate", "runAttempt", 1), ("candidate", "environment", "emulator"),
    ("recovery", "previousApkSha256", "6" * 64), ("recovery", "previousVersionCode", 7.0),
    ("recovery", "versionCode", 2**31), ("recovery", "signerSha256", "c" * 64),
    ("recovery", "outcome", "failed"), ("recovery", "glassesConfigurationVerified", 1),
    ("installed", "scope", "all-users"), ("installed", "comparison", "collision"),
    ("installed", "packages", {PACKAGE: {"state": "installed", "versionCode": 7}}),
    ("installed", "previousApk.signerSha256", "d" * 64), ("installed", "previousApk.apkSha256", "7" * 64),
    ("installed", "candidateCode", 8), ("installed", "signerHistory", "verified"),
    ("rehearsal", "syntheticRecords", 1), ("rehearsal", "stage", "install-recovery"),
    ("rehearsal", "builds.recovery.apkSha256", "d" * 64), ("rehearsal", "builds.previous.versionCode", 6.0),
    ("rehearsal", "builds.candidate.signerSha256", "a" * 64), ("rehearsal", "androidApi", 28),
    ("rehearsal", "builds.candidate.version", "1.5.0"), ("rehearsal", "abi", "unknown"),
    ("rehearsal", "inputSha256", {"package-lock.json": "1" * 64, "constraints.txt": "2" * 64, "build.gradle": "4" * 64}),
    ("rehearsal", "pendingAfterRecoveryInstall", True), ("rehearsal", "candidateReconnects", 1),
    ("rehearsal", "recoveryReconnects", 1), ("rehearsal", "candidateCut.deliveredBytes", 307),
    ("rehearsal", "candidateCut.profileAccepted", False), ("rehearsal", "candidateCut.postedDeletes", True),
    ("rehearsal", "recoveryCut.postedProfile", True), ("rehearsal", "recoveryCut.deliveredBytes", 152),
    ("rehearsal", "recoveryCut.responseBytes", None), ("rehearsal", "recoveryCut.full", True),
    ("rehearsal", "databaseRecovery.staleBackupRejected", False),
    ("rehearsal", "databaseRecovery.sourcesPreserved", False),
    ("rehearsal", "databaseRecovery.migrationStartsCompared", 1),
    ("rehearsal", "databaseRecovery.cursors", 2), ("rehearsal", "databaseRecovery.restoreMs", True),
    ("rehearsal", "databaseRecovery.reconcileAndVerifyMs", -1),
    ("rehearsal", "finalDatabase.cursors", 3), ("rehearsal", "finalDatabase.receipts", True),
    ("rehearsal", "finalState.deleted", False), ("rehearsal", "finalState.flagged", 1),
    ("rehearsal", "finalState.pending", False), ("rehearsal", "finalState.recoveryCursorAdvance", 2),
])
def test_rejects_incomplete_or_mixed_evidence(evidence, name, field, value, capsys):
    path = evidence / f"{name}.json"
    job = current = json.loads(path.read_text())
    *parents, last = field.split(".")
    for parent in parents:
        current = current[parent]
    current[last] = value
    path.write_text(json.dumps(job))
    assert gate.main([str(evidence)]) == 1
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert (result["outcome"], result["stage"]) == ("failed", name)
    assert "private-data" not in captured.out + captured.err and "builds" not in result


@pytest.mark.parametrize("invalid", ["", "f" * 64, "untrusted"])
def test_requires_a_separately_trusted_signer(evidence, invalid):
    assert gate.main([str(evidence), "--expected-sha256", invalid]) == 1


@pytest.mark.parametrize("case", ["missing", "duplicate", "infinite", "nan", "nested", "oversize", "link", "bad-utf8"])
def test_incomplete_and_ambiguous_reports_fail_closed(evidence, case):
    report = evidence / "rehearsal.json"
    raw = report.read_text()
    if case == "missing":
        report.unlink()
    elif case == "link":
        original = report.rename(evidence.parent / "moved")
        report.symlink_to(original)
    elif case == "bad-utf8":
        report.write_bytes(b"\xff")
    else:
        replacement = {"duplicate": raw.replace('"reports": 3', '"reports": 1, "reports": 3'),
                       "infinite": raw.replace("1.8", "1e900"), "nan": raw.replace("1.8", "NaN"),
                       "nested": "[" * 1200 + raw + "]" * 1200, "oversize": raw + " " * 16400}
        report.write_text(replacement[case])
    assert gate.main([str(evidence)]) == 1
