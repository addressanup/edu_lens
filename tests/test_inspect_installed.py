"""The distribution code comparison uses only the observed companion in the selected profile."""

import hashlib
import json
import subprocess
from types import SimpleNamespace

import pytest

from scripts import inspect_installed as inventory
from scripts.android_package import PACKAGE, PHONE_PACKAGE

SERIAL = "SYNTHETIC_PRIVATE_DEVICE"
QUERY = ("shell", "pm", "list", "packages", "--show-versioncode", "--user", "current", PACKAGE)


@pytest.fixture
def android(monkeypatch):
    replies = {("get-state",): "device", ("shell", "getprop", "sys.boot_completed"): "1",
               QUERY: f"package:{PHONE_PACKAGE} versionCode:80\npackage:{PACKAGE} versionCode:6"}
    calls = []

    def run(command, **kwargs):
        assert command[:3] == ["adb", "-s", SERIAL]
        args = tuple(command[3:])
        calls.append(args)
        reply = replies[args]
        if isinstance(reply, list):
            reply = reply.pop(0)
        if callable(reply):
            reply = reply()
        if isinstance(reply, Exception):
            raise reply
        return subprocess.CompletedProcess(command, 0, reply.encode())

    monkeypatch.setattr("scripts.android_device_check.shutil.which", lambda _: "adb")
    monkeypatch.setattr("scripts.android_device_check.subprocess.run", run)
    return replies, calls


def check_cli(capsys, *args):
    exit_code = inventory.main(["--serial", SERIAL, *args])
    streams = capsys.readouterr()
    assert SERIAL not in streams.out + streams.err
    return exit_code, json.loads(streams.out)


@pytest.mark.parametrize(("candidate", "comparison", "expected_exit"), [
    (7, "higher", 0), (6, "collision", 1), (1, "lower", 1),
])
def test_same_package_comparison_reads_only_metadata(android, capsys, candidate, comparison, expected_exit):
    replies, calls = android
    reply = replies[QUERY] + f"\npackage:{PACKAGE}.debug versionCode:300"
    replies[QUERY] = reply
    status, report = check_cli(capsys, "--candidate-code", str(candidate))
    assert calls == list(replies)
    assert report == {"format": 1, "scope": "selected-device-current-user", "signer": "unverified",
                      "packages": {PACKAGE: {"state": "installed", "versionCode": 6},
                                   PHONE_PACKAGE: {"state": "installed", "versionCode": 80}},
                      "candidateCode": candidate, "comparison": comparison}
    assert status == expected_exit


@pytest.mark.parametrize("output", ["", f"package:{PHONE_PACKAGE} versionCode:7", f"package:{PACKAGE}.other versionCode:0"])
def test_absent_companion_is_open_even_with_a_rehearsal_install(android, capsys, output):
    replies, _ = android
    replies[QUERY] = output
    status, report = check_cli(capsys)
    assert status == 0 and report["packages"][PACKAGE] == {"state": "absent"}
    assert "comparison" not in report
    status, report = check_cli(capsys, "--candidate-code", "7")
    assert status == 1 and report["comparison"] == "companion-absent"


@pytest.mark.parametrize("invalid", [
    f"package:{PACKAGE} versionCode:-1",
    f"package:{PACKAGE} versionCode:7\npackage:{PACKAGE} versionCode:8",
    f"Error: private details for {SERIAL}",
    subprocess.TimeoutExpired(["adb", "-s", SERIAL], timeout=30),
])
def test_malformed_or_interrupted_inventory_is_unverified(android, capsys, invalid):
    android[0][QUERY] = invalid
    status, report = check_cli(capsys, "--candidate-code", "10")
    assert status == 1
    assert report == {"format": 1, "scope": "selected-device-current-user", "state": "unverified"}


@pytest.mark.parametrize(("key", "value"), [(("get-state",), "offline"), (("shell", "getprop", "sys.boot_completed"), "")])
def test_unavailable_device_is_distinct_from_no_install(android, capsys, key, value):
    replies, calls = android
    replies[key] = value
    status, report = check_cli(capsys)
    assert (status, report["state"]) == (1, "unverified")
    assert QUERY not in calls


@pytest.mark.parametrize("arguments", [[], ["--candidate-code", "7"], ["--serial", SERIAL, "--candidate-code", SERIAL]])
def test_cli_requires_a_selected_device_and_sanitizes_parse_errors(android, capsys, arguments):
    with pytest.raises(SystemExit, match="2"):
        inventory.main(arguments)
    assert SERIAL not in capsys.readouterr().err and not android[1]


@pytest.mark.parametrize(("serial", "candidate"), [("", None), (" device", 6), (SERIAL, 0), (SERIAL, 2**31)])
def test_invalid_inputs_never_query_android(android, serial, candidate):
    with pytest.raises(inventory.DeviceError):
        inventory.inspect(serial, candidate)
    assert not android[1]


PIN = "6a" * 32
USER = ("shell", "am", "get-current-user")
APK_PATH = ("shell", "pm", "path", "--user", "current", PACKAGE)
INSTALLED = "/data/app/~~fake=/ai.edulens.student-test==/base.apk"
HASH = ("shell", "sha256sum", INSTALLED)


@pytest.fixture
def reference(android, tmp_path, monkeypatch):
    """Exercise the real SDK output parsers with local fixtures and a read-only adb stub."""
    apk = tmp_path / "SYNTHETIC_PRIVATE_REFERENCE.apk"
    apk.write_bytes(b"synthetic signed companion fixture")
    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
    replies, device_calls = android
    replies.update({USER: "0", APK_PATH: "package:" + INSTALLED, HASH: f"{digest}  {INSTALLED}"})
    adb = subprocess.run
    signer = ["apksigner", "verify", "--print-certs", str(apk)]
    badging = ["aapt2", "dump", "badging", str(apk)]
    output = {
        "apksigner": f"Signer #1 certificate DN: CN=Simulation\nSigner #1 certificate SHA-256 digest: {PIN}\n",
        "aapt2": f"package: name='{PACKAGE}' versionCode='6' versionName='1.4.0'\n",
    }
    sdk_calls = []

    def run(command, **kwargs):
        if command[0] == "adb":
            return adb(command, **kwargs)
        assert command in (signer, badging)
        sdk_calls.append(command[0])
        return subprocess.CompletedProcess(command, 0, output[command[0]])

    monkeypatch.setattr("scripts.android_package.shutil.which", lambda name: name)
    monkeypatch.setattr(inventory.subprocess, "run", run)
    monkeypatch.delenv("EDULENS_RELEASE_CERT_SHA256", raising=False)
    return SimpleNamespace(apk=apk, digest=digest, replies=replies, device_calls=device_calls,
                           sdk_calls=sdk_calls, output=output)


def check_reference(capsys, fixture, *args):
    status = inventory.main(["--serial", SERIAL, "--previous-apk", str(fixture.apk), *args])
    streams = capsys.readouterr()
    for value in (SERIAL, str(fixture.apk.parent), fixture.apk.name, INSTALLED, "PRIVATE-SDK-DATA"):
        assert value not in streams.out + streams.err
    return status, json.loads(streams.out)


def test_matched_reference_certificate_version_and_installed_bytes(reference, monkeypatch, capsys):
    monkeypatch.setenv("EDULENS_RELEASE_CERT_SHA256", PIN.upper())
    original = (reference.apk.stat().st_mtime_ns, reference.apk.read_bytes())
    status, result = check_reference(capsys, reference, "--candidate-code", "7")
    assert status == 0 and result["comparison"] == "higher"
    assert result["signer"] == "matched-reference-apk" and result["signerHistory"] == "unverified"
    assert result["previousApk"] == {"comparison": "exact-match", "package": PACKAGE, "versionCode": 6,
                                     "apkSha256": reference.digest, "signerSha256": PIN}
    assert reference.sdk_calls == ["apksigner", "aapt2"]
    assert reference.device_calls == [
        USER, ("get-state",), ("shell", "getprop", "sys.boot_completed"), QUERY, APK_PATH, HASH,
        ("get-state",), ("shell", "getprop", "sys.boot_completed"), QUERY, APK_PATH, HASH, USER,
    ]
    assert (reference.apk.stat().st_mtime_ns, reference.apk.read_bytes()) == original


def test_reference_pin_overrides_environment_and_equal_proposed_code_still_fails(reference, monkeypatch, capsys):
    monkeypatch.setenv("EDULENS_RELEASE_CERT_SHA256", "9" * 64)
    status, result = check_reference(capsys, reference, "--expected-sha256", PIN, "--candidate-code", "6")
    assert status == 1 and result["comparison"] == "collision" and result["previousApk"]["comparison"] == "exact-match"


def test_reference_and_candidate_code_are_independent_options(reference, monkeypatch, capsys):
    monkeypatch.setenv("EDULENS_RELEASE_CERT_SHA256", PIN)
    status, result = check_reference(capsys, reference)
    assert status == 0 and "candidateCode" not in result and "comparison" not in result
    assert result["previousApk"]["signerSha256"] == PIN
    reference.sdk_calls.clear()
    status, result = check_cli(capsys)
    assert status == 0 and result["signer"] == "unverified" and "previousApk" not in result
    assert not reference.sdk_calls


@pytest.mark.parametrize("issue", [
    "missing pin", "wrong pin", "malformed pin", "debug signer", "two signers", "wrong package", "split reference",
    "missing reference", "version mismatch", "missing install", "inventory changed", "wrong bytes",
    "split install", "different bytes on reread", "changed reference", "changed user", "unknown user",
])
def test_failed_reference_verification_emits_no_confident_or_private_evidence(reference, capsys, issue):
    r = reference
    args = ["--expected-sha256", PIN]
    if issue == "missing pin":
        args.clear()
    elif issue == "wrong pin":
        args[-1] = "0" * 64
    elif issue == "malformed pin":
        args[-1] = "PRIVATE-SDK-DATA"
    elif issue == "debug signer":
        r.output["apksigner"] = r.output["apksigner"].replace("Simulation", "Android Debug")
    elif issue == "two signers":
        r.output["apksigner"] += r.output["apksigner"].replace("#1", "#2")
    elif issue == "wrong package":
        r.output["aapt2"] = r.output["aapt2"].replace(PACKAGE, PHONE_PACKAGE)
    elif issue == "split reference":
        r.output["aapt2"] = r.output["aapt2"].strip() + " split='config.en'\n"
    elif issue == "missing reference":
        r.apk.unlink()
    elif issue == "version mismatch":
        r.replies[QUERY] = f"package:{PACKAGE} versionCode:5"
    elif issue == "missing install":
        r.replies[QUERY] = ""
    elif issue == "inventory changed":
        r.replies[QUERY] = [r.replies[QUERY], f"package:{PACKAGE} versionCode:7"]
    elif issue == "wrong bytes":
        r.replies[HASH] = "0" * 64 + "  " + INSTALLED
    elif issue == "split install":
        r.replies[APK_PATH] += "\npackage:/data/app/PRIVATE-SDK-DATA/split_config.en.apk"
    elif issue == "different bytes on reread":
        r.replies[HASH] = [r.replies[HASH], "0" * 64 + "  " + INSTALLED]
    elif issue == "changed reference":
        def replace_reference():
            r.apk.write_bytes(b"changed fixture")
            return r.digest + "  " + INSTALLED

        r.replies[HASH] = [r.replies[HASH], replace_reference]
    elif issue == "changed user":
        r.replies[USER] = ["0", "10"]
    elif issue == "unknown user":
        r.replies[USER] = "PRIVATE-SDK-DATA"
    status, result = check_reference(capsys, r, *args)
    assert status == 1 and result == {"format": 1, "scope": "selected-device-current-user", "state": "unverified"}
    if issue in {"missing pin", "wrong pin", "malformed pin", "debug signer", "two signers", "wrong package",
                 "split reference", "missing reference"}:
        assert not r.device_calls
    if issue == "split install":
        assert HASH not in r.device_calls


def test_explicit_pin_alone_fails_before_a_device_read(android, capsys):
    status, result = check_cli(capsys, "--expected-sha256", PIN)
    assert status == 1 and result["state"] == "unverified" and not android[1]
