"""Read EduLens version codes and optionally match the installed companion to a signed APK."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

if __package__:
    from .android_device_check import DeviceArgumentParser, DeviceError, Phone
    from .android_package import (
        PACKAGE,
        PHONE_PACKAGE,
        InstalledApkError,
        installed_bytes,
        packaged_version,
        stable_apk,
    )
    from .verify_android_signer import verify
else:
    from android_device_check import DeviceArgumentParser, DeviceError, Phone
    from android_package import (
        PACKAGE,
        PHONE_PACKAGE,
        InstalledApkError,
        installed_bytes,
        packaged_version,
        stable_apk,
    )
    from verify_android_signer import verify


def installed_codes(device):
    if device.run("get-state") != "device" or device.run("shell", "getprop", "sys.boot_completed") != "1":
        raise DeviceError("Connect and authorize the selected Android device and wait for it to finish booting.")
    # PackageManager's filter is a substring match. Accept only exact app IDs into the result.
    output = device.run("shell", "pm", "list", "packages", "--show-versioncode", "--user", "current", PACKAGE)
    codes = {PACKAGE: None, PHONE_PACKAGE: None}
    for line in output.splitlines():
        match = re.fullmatch(r"package:([A-Za-z0-9_.]+) versionCode:([0-9]{1,19})", line)
        if not match:
            raise DeviceError("Android returned an unreadable package inventory.")
        package, digits = match.groups()
        if package in codes:
            if codes[package] is not None:
                raise DeviceError("Android returned conflicting package inventory entries.")
            codes[package] = int(digits)
    return codes


def _current_user(device):
    user = device.run("shell", "am", "get-current-user")
    if not re.fullmatch(r"0|[1-9][0-9]{0,9}", user):
        raise DeviceError("Android could not identify the current user.")
    return user


def _match_previous(serial, apk, expected):
    if not expected:
        raise DeviceError("Supply the trusted signing certificate fingerprint for the previous APK.")
    try:
        if not apk.is_file():
            raise DeviceError("Supply a readable, standalone previous APK.")
        with stable_apk(apk) as digest:
            try:
                certificate = verify(apk, expected)
            except ValueError:
                raise DeviceError("The previous APK could not be verified against the trusted certificate.") from None
            version = packaged_version(apk)
            device = Phone(serial, PACKAGE)
            user = _current_user(device)
            codes = installed_codes(device)
            if codes[PACKAGE] != version.code:
                raise DeviceError("The installed companion version code differs from the previous APK or is absent.")
            installed_bytes(device, PACKAGE, digest)
            if codes != installed_codes(device):
                raise DeviceError("The installed package inventory changed during comparison.")
            installed_bytes(device, PACKAGE, digest)
            if _current_user(device) != user:
                raise DeviceError("The current Android user changed during comparison.")
    except InstalledApkError:
        raise DeviceError("The installed standalone companion APK could not be matched to the previous APK.") from None
    except (OSError, ValueError, subprocess.SubprocessError):
        raise DeviceError("The previous APK could not be read or changed during comparison.") from None
    return codes, {"comparison": "exact-match", "package": PACKAGE, "versionCode": version.code,
                   "apkSha256": digest, "signerSha256": certificate}


def inspect(serial, candidate_code, *, previous_apk=None, expected_sha256=None):
    if not serial.strip() or serial != serial.strip() or serial.startswith("-") or not serial.isprintable():
        raise DeviceError("Specify the serial of one Android device.")
    if candidate_code is not None and (type(candidate_code) is not int or not 1 <= candidate_code <= 2**31 - 1):
        raise DeviceError("Choose a positive candidate version code within the signed 32-bit range.")
    result = {"format": 1, "scope": "selected-device-current-user", "signer": "unverified", "packages": {}}
    if previous_apk is None:
        if expected_sha256 is not None:
            raise DeviceError("Supply the previous APK to compare its signing certificate.")
        codes = installed_codes(Phone(serial, PACKAGE))
    else:
        expected = expected_sha256 if expected_sha256 is not None else os.getenv("EDULENS_RELEASE_CERT_SHA256")
        codes, reference = _match_previous(serial, Path(previous_apk), expected)
        result.update(previousApk=reference, signer="matched-reference-apk", signerHistory="unverified")
    for package, code in codes.items():
        result["packages"][package] = {"state": "installed", "versionCode": code} if code is not None else {"state": "absent"}
    if candidate_code is not None:
        previous = codes[PACKAGE]
        if previous is None:
            comparison = "companion-absent"
        elif candidate_code > previous:
            comparison = "higher"
        elif candidate_code == previous:
            comparison = "collision"
        else:
            comparison = "lower"
        result.update(candidateCode=candidate_code, comparison=comparison)
    return result


def main(argv=None):
    parser = DeviceArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--serial", required=True, help="explicit adb target from adb devices")
    parser.add_argument("--candidate-code", type=int, help="compare a proposed code with the installed companion")
    parser.add_argument("--previous-apk", type=Path, help="match the installed companion to this signed standalone APK")
    parser.add_argument("--expected-sha256", help="trusted previous APK signing certificate SHA-256, defaults to EDULENS_RELEASE_CERT_SHA256")
    args = parser.parse_args(argv)
    try:
        result = inspect(args.serial, args.candidate_code, previous_apk=args.previous_apk, expected_sha256=args.expected_sha256)
    except DeviceError as error:
        print(str(error), file=sys.stderr)
        print(json.dumps({"format": 1, "scope": "selected-device-current-user", "state": "unverified"}))
        return 1
    print(json.dumps(result, indent=2))
    return int(args.candidate_code is not None and result["comparison"] != "higher")


if __name__ == "__main__":
    sys.exit(main())
