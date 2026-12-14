"""Distribution checks use synthetic Android SDK output. They never need release credentials."""

import hashlib
import json
import shutil
from subprocess import CompletedProcess

import pytest

from scripts import android_package as package
from scripts import verify_android_signer as signer


def test_repository_agrees_on_a_companion_version():
    assert package.declared_version().code > 0


@pytest.mark.parametrize("instrumentation", [False, True])
def test_current_build_requires_both_the_correct_catalog_and_clean_libraries(tmp_path, monkeypatch, instrumentation):
    apk = tmp_path / "build.apk"
    calls = []
    catalog = {"reportItems": 15, "practiceTopics": 15}

    def assets(path, *, instrumentation):
        calls.append((path, instrumentation))
        return catalog

    monkeypatch.setattr(package, "verify_practice_assets", assets)
    monkeypatch.setattr(package, "verify_native_paths", lambda path: calls.append(path))
    assert package.verify_build_contents(apk, instrumentation=instrumentation) == catalog
    assert calls == [(apk, instrumentation), apk]

    def reject(_):
        raise ValueError("Private build path.")

    monkeypatch.setattr(package, "verify_native_paths", reject)
    with pytest.raises(ValueError, match="Private build path"):
        package.verify_build_contents(apk, instrumentation=instrumentation)


@pytest.mark.parametrize("drift", ["expo", "package", "lock", "lock root", "native", "app id"])
def test_source_version_drift_blocks_distribution(tmp_path, drift):
    for file in ("app.json", "package.json", "package-lock.json", "modules/edulens-glasses/android/build.gradle"):
        (tmp_path / file).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(package.MOBILE / file, tmp_path / file)
    original = package.declared_version(tmp_path)
    if drift == "native":
        gradle = tmp_path / file
        gradle.write_text(gradle.read_text().replace(f"versionCode {original.code}", "versionCode 0"))
    else:
        filename = {"expo": "app.json", "app id": "app.json", "package": "package.json"}.get(drift, "package-lock.json")
        path = tmp_path / filename
        contents = json.loads(path.read_text())
        if drift == "expo":
            contents["expo"]["android"]["versionCode"] += 1
        elif drift == "app id":
            contents["expo"]["android"]["package"] = "other.app"
        elif drift == "lock root":
            contents["packages"][""]["version"] += "-stale"
        else:
            contents["version"] += "-stale"
        path.write_text(json.dumps(contents))
    with pytest.raises(ValueError, match="Align"):
        package.declared_version(tmp_path)


BADGE = "package: name='ai.edulens.student' versionCode='6' versionName='1.4.0'"
MANIFEST = """
  E: manifest (line=1)
      E: application (line=3)
        A: http://schemas.android.com/apk/res/android:allowBackup(0x01010280)=false
        A: android:debuggable=false
        E: meta-data (line=4)
          A: android:name="com.meta.wearable.mwdat.APPLICATION_ID" (Raw: "name")
          A: android:value=@0x701
        E: meta-data (line=5)
          A: android:name="com.meta.wearable.mwdat.CLIENT_TOKEN"
          A: android:value=@0x702
"""
RESOURCES = """
    resource 0x701 string/edulens_meta_app_id
      () "123"
    resource 0x702 string/edulens_meta_client_token
      () "synthetic-token"
"""


@pytest.fixture
def sdk(monkeypatch, tmp_path):
    candidate, previous = tmp_path / "candidate.apk", tmp_path / "previous.apk"
    candidate.write_bytes(b"test candidate")
    previous.write_bytes(b"test previous")
    responses = {"xmltree": MANIFEST, "resources": RESOURCES, "badging": BADGE,
                 "previous": BADGE.replace("versionCode='6'", "versionCode='5'")}
    verified = []

    def run(command, **_options):
        assert command[:2] == ["aapt2", "dump"]
        return CompletedProcess(command, 0, responses["previous" if command[-1] == str(previous) else command[2]])

    monkeypatch.setenv("MWDAT_APPLICATION_ID", "123")
    monkeypatch.setenv("MWDAT_CLIENT_TOKEN", "synthetic-token")
    monkeypatch.setattr(package, "sdk_tool", lambda name: name)
    monkeypatch.setattr(signer, "sdk_tool", lambda name: name)
    monkeypatch.setattr(signer, "declared_version", lambda: package.Version("1.4.0", 6))
    monkeypatch.setattr(signer, "verify_build_contents", lambda _: None)
    monkeypatch.setattr(signer, "verify", lambda path, cert: verified.append((path, cert)) or cert)
    monkeypatch.setattr(package.subprocess, "run", run)
    return candidate, previous, responses, verified


def test_candidate_compares_both_inputs_and_binds_signer_and_digest(sdk):
    candidate, previous, _, verified = sdk
    result = signer.check_distribution(candidate, "pinned", glasses=True, previous=previous)
    assert result == ("pinned", package.Version("1.4.0", 6), hashlib.sha256(candidate.read_bytes()).hexdigest())
    assert verified == [(candidate, "pinned"), (previous, "pinned")]


@pytest.mark.parametrize("field,replacement", [
    ("badging", BADGE.replace("ai.edulens.student", "other.product")),
    ("badging", BADGE.replace("1.4.0", "1.3.0")),
    ("badging", BADGE.replace("'6'", "'7'")),
    ("badging", BADGE + "\n" + BADGE),
    ("badging", BADGE + " split='feature'"),
    ("badging", BADGE + "\napplication-debuggable"),
    ("previous", BADGE),
    ("previous", BADGE.replace("'6'", "'7'")),
    ("xmltree", MANIFEST.replace("allowBackup", "unknown")),
    ("xmltree", MANIFEST.replace("debuggable=false", "debuggable=true")),
    ("xmltree", MANIFEST.replace("debuggable=false", "testOnly=true")),
    ("xmltree", MANIFEST.replace("APPLICATION_ID", "APPLICATION_ID extra")),
    ("xmltree", MANIFEST.replace("CLIENT_TOKEN", "CLIENT_TOKEN ")),
    ("xmltree", MANIFEST.replace("@0x702", "@0x701")),
    ("xmltree", MANIFEST.replace("E: application", "E: activity")),
    ("xmltree", MANIFEST + "          A: android:resource=@0x701\n"),
    ("resources", RESOURCES + '      (en) "different"\n'),
    ("resources", RESOURCES.replace("0x701", "0x703")),
])
def test_rejects_wrong_identity_or_unsafe_manifest_without_revealing_values(sdk, field, replacement):
    candidate, previous, responses, _ = sdk
    responses[field] = replacement
    with pytest.raises(ValueError) as error:
        signer.check_distribution(candidate, "pinned", glasses=True, previous=previous)
    assert "synthetic-token" not in str(error.value)


@pytest.mark.parametrize("target", ["candidate", "previous"])
def test_replacing_a_package_mid_check_cannot_produce_a_receipt(sdk, monkeypatch, target):
    candidate, previous, _, _ = sdk

    def verify(path, expected):
        if path.stem == target:
            path.write_bytes(b"replacement")
        return expected

    monkeypatch.setattr(signer, "verify", verify)
    with pytest.raises(ValueError, match="changed during"):
        signer.check_distribution(candidate, "pinned", previous=previous)


@pytest.fixture
def phone_sdk(sdk):
    from zipfile import ZipFile

    candidate, _, responses, _ = sdk
    responses["badging"] = BADGE.replace(package.PACKAGE, package.PHONE_PACKAGE) + """
uses-permission: name='android.permission.INTERNET'
uses-permission: name='android.permission.CAMERA'
uses-permission: name='android.permission.RECORD_AUDIO'
"""
    responses["xmltree"] = MANIFEST.split("E: meta-data")[0] + """
        E: activity (line=4)
          A: android:name="ai.edulens.glasses.PhoneStandActivity"
          E: intent-filter
            E: data
              A: android:scheme(0x01010027)="edulens-phone"
"""
    responses["resources"] = '    resource 0x701 string/app_name\n      () "Phone rehearsal"\n'
    with ZipFile(candidate, "w") as archive:
        archive.writestr("classes.dex", b"Lai/edulens/glasses/PhoneStandActivity;")
    return candidate, responses


def test_phone_artifact_requires_explicit_selection_and_cannot_pass_distribution(phone_sdk):
    apk, _ = phone_sdk
    assert package.packaged_version(apk, package=package.PHONE_PACKAGE) == package.Version("1.4.0", 6)
    with pytest.raises(ValueError, match="application ID"):
        signer.check_distribution(apk, "pinned")


@pytest.mark.parametrize("key,extra", [
    ("badging", "uses-permission: name='android.permission.FOREGROUND_SERVICE'"),
    ("badging", "uses-permission-sdk-23: name='android.permission.BLUETOOTH_CONNECT'"),
    ("badging", "uses-permission: name='android.permission.POST_NOTIFICATIONS'"),
    ("badging", "uses-feature: name='android.hardware.bluetooth_le'"),
    ("xmltree", 'A: android:scheme="edulens"'),
    ("xmltree", 'A: android:name="ai.edulens.glasses.LessonService"'),
    ("xmltree", 'A: android:name="com.facebook.stella"'),
    ("xmltree", 'A: android:name="com.meta.wearable.mwdat.APPLICATION_ID"'),
    ("resources", RESOURCES),
])
def test_refuse_residual_wearable_permissions_components_and_settings(phone_sdk, key, extra):
    apk, outputs = phone_sdk
    outputs[key] += "\n" + extra
    with pytest.raises(ValueError):
        package.packaged_version(apk, package=package.PHONE_PACKAGE)


@pytest.mark.parametrize("filename,code", [
    ("classes2.dex", b"Lcom/meta/wearable/dat/core/Wearables;"),
    ("classes10.dex", b"Lai/edulens/glasses/GlassesSpeaker;"),
    ("lib/arm64-v8a/libwearable_qpl3p.so", b"library"),
])
def test_refuse_wearable_code_in_additional_dex_or_native_library(phone_sdk, filename, code):
    from zipfile import ZipFile

    apk, _ = phone_sdk
    with ZipFile(apk, "a") as archive:
        archive.writestr(filename, code)
    with pytest.raises(ValueError, match="wearable"):
        package.packaged_version(apk, package=package.PHONE_PACKAGE)


@pytest.mark.parametrize("key,old,new", [
    ("badging", package.PHONE_PACKAGE, package.PACKAGE),
    ("badging", "android.permission.CAMERA", "android.permission.UNKNOWN"),
    ("xmltree", "PhoneStandActivity", "UnknownActivity"),
    ("xmltree", "edulens-phone", "wrong-scheme"),
    ("xmltree", "allowBackup(0x01010280)=false", "allowBackup(0x01010280)=true"),
    ("resources", "resource 0x", "unknown format"),
])
def test_reject_invalid_phone_artifact(phone_sdk, key, old, new):
    apk, outputs = phone_sdk
    outputs[key] = outputs[key].replace(old, new)
    with pytest.raises(ValueError):
        package.packaged_version(apk, package=package.PHONE_PACKAGE)


def test_incomplete_archive_fails_closed(phone_sdk):
    apk, _ = phone_sdk
    apk.write_bytes(b"truncated")
    with pytest.raises(ValueError, match="inspect the phone"):
        package.packaged_version(apk, package=package.PHONE_PACKAGE)


def test_current_signed_candidate_cannot_skip_the_catalog_check(sdk, monkeypatch):
    candidate, previous, _, _ = sdk
    inspected = []

    def reject(apk):
        inspected.append(apk)
        raise ValueError("Unexpected report catalog.")

    monkeypatch.setattr(signer, "verify_build_contents", reject)
    with pytest.raises(ValueError, match="catalog"):
        signer.check_distribution(candidate, "pinned", previous=previous)
    assert inspected == [candidate]
