"""Read and compare companion identities without installing an Android package."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from .android_build_paths import verify_native_paths
    from .practice_assets import verify_practice_assets
else:
    from android_build_paths import verify_native_paths
    from practice_assets import verify_practice_assets

PACKAGE = "ai.edulens.student"
PHONE_PACKAGE = PACKAGE + ".phone"
MOBILE = Path(__file__).resolve().parents[1] / "mobile"


def verify_build_contents(apk, *, instrumentation=False):
    """Check current builds without imposing the current asset layout on older installations."""
    counts = verify_practice_assets(apk, instrumentation=instrumentation)
    verify_native_paths(apk)
    return counts


@dataclass(frozen=True)
class Version:
    name: str
    code: int


@contextmanager
def stable_apk(apk):
    """Don't attach an earlier signature check to a concurrent rebuild's digest."""
    def digest():
        with apk.open("rb") as source:
            return hashlib.file_digest(source, "sha256").hexdigest()

    before = digest()
    yield before
    if digest() != before:
        raise ValueError("The APK changed during verification. Finish building before checking it.")


class InstalledApkError(RuntimeError):
    """An installed APK could not be matched to the expected build."""


def installed_bytes(device, package, expected):
    """Read the installed file, even when adb reported a successful install."""
    paths = device.run("shell", "pm", "path", "--user", "current", package).splitlines()
    match = re.fullmatch(r"package:(/data/app/[A-Za-z0-9_~+=./-]+/base\.apk)", paths[0]) if len(paths) == 1 else None
    if not match or any(part in ("", ".", "..") for part in match[1][1:].split("/")):
        raise InstalledApkError("Expected a single installed standalone APK.")
    if device.run("shell", "sha256sum", match[1]).split() != [expected, match[1]]:
        raise InstalledApkError("Installed APK differs from the build under test.")


def sdk_tool(name):
    executable = shutil.which(name)
    if executable:
        return executable
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if sdk:
        tools = Path(sdk) / "build-tools"
        installed = [path for path in tools.glob(f"*/{name}")
                     if re.fullmatch(r"\d+(?:\.\d+)*", path.parent.name) and path.is_file()]
        if installed:
            return str(max(installed, key=lambda path: tuple(map(int, path.parent.name.split(".")))))
    raise ValueError(f"Set ANDROID_HOME or place {name} on PATH.")


def declared_version(mobile=MOBILE):
    """Reject stale package/lock or native-module versions before a distribution check."""
    try:
        expo = json.loads((mobile / "app.json").read_text())["expo"]
        android = expo["android"]
        version = Version(expo["version"], android["versionCode"])
        package = json.loads((mobile / "package.json").read_text())
        lock = json.loads((mobile / "package-lock.json").read_text())
        names = [package["version"], lock["version"], lock["packages"][""]["version"]]
        identity = android["package"]
        gradle = (mobile / "modules/edulens-glasses/android/build.gradle").read_text()
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise ValueError("Cannot read the companion version declarations.") from error
    if (identity != PACKAGE or type(version.code) is not int or version.code <= 0
            or not isinstance(version.name, str) or not version.name.strip()
            or any(name != version.name for name in names)
            or re.findall(r"^\s*version\s*=\s*['\"]([^'\"]+)['\"]", gradle, re.MULTILINE) != [version.name]
            or re.findall(r"^\s*versionName\s+['\"]([^'\"]+)['\"]", gradle, re.MULTILINE) != [version.name]
            or re.findall(r"^\s*versionCode\s+([0-9]+)\s*$", gradle, re.MULTILINE) != [str(version.code)]):
        raise ValueError("Align the EduLens application ID and version in Expo, npm, its lockfile and the native module.")
    return version


def verify_manifest(apk, references):
    result = subprocess.run([sdk_tool("aapt2"), "dump", "xmltree", "--file", "AndroidManifest.xml", str(apk)],
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise ValueError("Could not inspect the final Android manifest.")
    # aapt2 uses indentation to distinguish application metadata from activity metadata.
    parents, applications, metadata = [], [], []
    for line in result.stdout.splitlines():
        element = re.match(r"^( *)E: ([\w.-]+)", line)
        if element:
            indent = len(element[1])
            while parents and parents[-1][0] >= indent:
                parents.pop()
            attrs = {}
            parents.append((indent, element[2], attrs))
            path = [node[1] for node in parents]
            if path == ["manifest", "application"]:
                applications.append(attrs)
            if path == ["manifest", "application", "meta-data"]:
                metadata.append(attrs)
            continue
        attr = re.match(r'^\s*A: (?:http://schemas.android.com/apk/res/android|android):(\w+)(?:\(0x\w+\))?='
                        r'("[^"]*"|[^"\s]+)(?:\s|$)', line)
        if attr and parents:
            parents[-1][2][attr[1]] = attr[2].strip('"')
    if (len(applications) != 1 or applications[0].get("allowBackup") != "false"
            or any(applications[0].get(flag, "false") != "false" for flag in ("debuggable", "testOnly"))):
        raise ValueError("The companion must disable backup, debugging and test-only installation.")
    for name, reference in references.items():
        matches = [attrs for attrs in metadata if attrs.get("name") == name]
        if len(matches) != 1 or matches[0].get("value") != reference or "resource" in matches[0]:
            raise ValueError("The application manifest does not reference the expected Meta resources.")
    return result.stdout


def packaged_version(apk, *, package=PACKAGE):
    if package not in (PACKAGE, PHONE_PACKAGE):
        raise ValueError("Unrecognized EduLens application ID.")
    if not apk.is_file():
        raise ValueError("Supply a built companion APK.")
    result = subprocess.run([sdk_tool("aapt2"), "dump", "badging", str(apk)],
                            capture_output=True, text=True, check=False)
    lines = re.findall(r"^package: (.*)$", result.stdout, re.MULTILINE)
    if result.returncode or len(lines) != 1 or not lines[0].startswith(f"name='{package}' "):
        raise ValueError("This APK must have the EduLens companion application ID.")
    attributes = dict(re.findall(r"(\w+)='([^']*)'", lines[0]))
    code = attributes.get("versionCode", "")
    name = attributes.get("versionName", "")
    if not name or not re.fullmatch("[1-9][0-9]*", code):
        raise ValueError("The APK needs a version name and a positive version code.")
    if ("split" in attributes or attributes.get("versionCodeMajor", "0") != "0"
            or re.search(r"^application-debuggable\b", result.stdout, re.MULTILINE)):
        raise ValueError("Expected a standalone, non-debuggable companion APK with a standard version code.")
    if package == PHONE_PACKAGE:
        verify_phone_rehearsal(apk, result.stdout)
    return Version(name, int(code))


def verify_phone_rehearsal(apk, badge):
    """Check the merged app, including permissions and code contributed by dependencies."""
    permissions = set(re.findall(r"^uses-permission[^:]*: name='android.permission\.([^']+)'", badge, re.MULTILINE))
    if not {"CAMERA", "RECORD_AUDIO", "INTERNET"} <= permissions:
        raise ValueError("Missing phone lesson permissions.")
    if permissions - {"CAMERA", "RECORD_AUDIO", "INTERNET"} or "android.hardware.bluetooth" in badge:
        raise ValueError("Unexpected permissions or Bluetooth features in the phone rehearsal.")
    manifest = verify_manifest(apk, {})
    schemes = re.findall(r':scheme(?:\(0x\w+\))?="([^"]+)"', manifest)
    if ("edulens-phone" not in schemes or "edulens" in schemes
            or '"ai.edulens.glasses.PhoneStandActivity"' not in manifest
            or any(token in manifest for token in ("com.meta.wearable", "com.facebook.stella",
                                                    "ai.edulens.glasses.LessonService", "android.permission.BLUETOOTH"))):
        raise ValueError("The packaged manifest does not match the phone rehearsal.")
    result = subprocess.run([sdk_tool("aapt2"), "dump", "resources", str(apk)],
                            capture_output=True, text=True, check=False)
    if result.returncode or "resource 0x" not in result.stdout or "string/edulens_meta_" in result.stdout:
        raise ValueError("Expected phone resources without Meta integration settings.")
    try:
        with zipfile.ZipFile(apk) as archive:
            if "classes.dex" not in archive.namelist():
                raise ValueError("Missing compiled Android classes.")
            for entry in archive.infolist():
                if Path(entry.filename).name in {"libairbridge_jni.so", "libairshield_light_mbed_jni.so",
                                                 "libairship_multiscope_jni.so", "libwearable_qpl3p.so"}:
                    raise ValueError("The phone rehearsal contains wearable native libraries.")
                if re.fullmatch(r"classes\d*\.dex", entry.filename):
                    code = archive.read(entry)
                    if any(token in code for token in (b"Lcom/meta/wearable/", b"Lai/edulens/glasses/LessonService;",
                                                       b"Lai/edulens/glasses/GlassesSpeaker;",
                                                       b"Lai/edulens/glasses/WearableLesson;")):
                        raise ValueError("The phone rehearsal contains wearable code.")
    except zipfile.BadZipFile as error:
        raise ValueError("Could not inspect the phone rehearsal APK.") from error
