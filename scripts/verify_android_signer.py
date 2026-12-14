"""Verify a distribution APK against its source version, expected signer and optional predecessor."""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

if __package__:
    from .android_package import (
        PACKAGE,
        declared_version,
        packaged_version,
        sdk_tool,
        stable_apk,
        verify_build_contents,
        verify_manifest,
    )
else:
    from android_package import (
        PACKAGE,
        declared_version,
        packaged_version,
        sdk_tool,
        stable_apk,
        verify_build_contents,
        verify_manifest,
    )


def signer_in_sdk():
    return sdk_tool("apksigner")


def verify_glasses(apk):
    # Read only the final APK. Never print the resource dump or either configured value.
    expected = {
        "edulens_meta_app_id": os.getenv("MWDAT_APPLICATION_ID", ""),
        "edulens_meta_client_token": os.getenv("MWDAT_CLIENT_TOKEN", ""),
    }
    if any(not value.strip() or value != value.strip() or re.fullmatch("0+", value) for value in expected.values()):
        raise ValueError("Set both expected Meta integration values before verifying a glasses APK.")
    result = subprocess.run([sdk_tool("aapt2"), "dump", "resources", str(apk)],
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise ValueError("The Android SDK could not inspect the packaged resources.")
    references = {}
    for name, value in expected.items():
        # The plugin emits only a default, non-localized string. A second configuration
        # could silently select a different integration on a different device.
        matches = re.findall(rf'^[ \t]*resource (0x[0-9a-f]+) string/{name}[ \t]*\n((?:[ \t]+\([^\n]*\n?)+)',
                             result.stdout, re.MULTILINE)
        if len(matches) != 1 or matches[0][1].strip() != f'() "{value}"':
            raise ValueError("Packaged Meta integration values are missing or do not match the release configuration.")
        references[name] = "@" + matches[0][0]
    return {"com.meta.wearable.mwdat.APPLICATION_ID": references["edulens_meta_app_id"],
            "com.meta.wearable.mwdat.CLIENT_TOKEN": references["edulens_meta_client_token"]}


def verify(apk, expected):
    expected = expected.strip().replace(":", "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Supply the expected 64-digit SHA-256 signing certificate fingerprint.")
    result = subprocess.run([signer_in_sdk(), "verify", "--print-certs", str(apk)],
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise ValueError("The Android SDK could not verify this APK's signature.")
    # Build Tools 37 prints the signing scheme in place of the signer number.
    signer = r"^(?:Signer #\d+|V\d+(?:\.\d+)? Signer:) certificate "
    fingerprints = re.findall(signer + r"SHA-256 digest: ([a-fA-F0-9]{64})$", result.stdout, flags=re.MULTILINE)
    subjects = re.findall(signer + r"DN: (.+)$", result.stdout, flags=re.MULTILINE)
    if len(subjects) != 1 or re.search(r"(?:^|,)\s*CN\s*=\s*Android Debug\s*(?:,|$)", subjects[0], re.IGNORECASE):
        raise ValueError("A distribution APK must have one release signer. Check the Android Debug certificate.")
    if len(fingerprints) != 1 or fingerprints[0].lower() != expected:
        raise ValueError("The APK signer does not match the expected release certificate.")
    return expected


def _inspect_distribution(apk, expected, glasses, previous):
    predecessor = {}
    with stable_apk(apk) as digest:
        fingerprint = verify(apk, expected)
        version = packaged_version(apk)
        if version != declared_version():
            raise ValueError("The packaged version name or code differs from this checkout.")
        verify_manifest(apk, verify_glasses(apk) if glasses else {})
        verify_build_contents(apk)
        if previous is not None:
            with stable_apk(previous) as previous_digest:
                verify(previous, fingerprint)
                previous_code = packaged_version(previous).code
                if previous_code >= version.code:
                    raise ValueError("The candidate version code must be higher than the previous APK's.")
                predecessor = {"previousApkSha256": previous_digest, "previousVersionCode": previous_code}
    return fingerprint, version, digest, predecessor


def check_distribution(apk, expected, *, glasses=False, previous=None):
    fingerprint, version, digest, _ = _inspect_distribution(apk, expected, glasses, previous)
    return fingerprint, version, digest


def _report(args):
    # The original signer command needs only the standard library and Android SDK.
    # Load the verification runner only when a report is requested.
    if not __package__:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.verification_report import run_gate

    def inspect(summary):
        summary["stage"] = "apk"
        fingerprint, version, digest, predecessor = _inspect_distribution(
            args.apk, args.expected_sha256, args.glasses, args.previous_apk)
        summary.update(package=PACKAGE, version=version.name, versionCode=version.code, apkSha256=digest,
                       signerSha256=fingerprint, glassesConfigurationVerified=args.glasses, **predecessor)

    return run_gate(args.report, "apk", inspect)


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid arguments. Use --help for the required inputs.\n")


def main(argv=None):
    parser = _ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--expected-sha256", default=os.getenv("EDULENS_RELEASE_CERT_SHA256", ""))
    parser.add_argument("--glasses", action="store_true", help="also compare packaged Meta values with the environment")
    parser.add_argument("--previous-apk", type=Path, help="verify the previous signer, app ID and version increase")
    parser.add_argument("--report", type=Path, help="new JSON file for the sanitized verification result")
    args = parser.parse_args(argv)
    if args.report is not None:
        return _report(args)
    try:
        fingerprint, version, digest = check_distribution(
            args.apk, args.expected_sha256, glasses=args.glasses, previous=args.previous_apk)
    except (OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, "APK verification failed. Check the files, expected signing certificate and build configuration.\n")
    print(f"Verified distribution signer SHA-256 {fingerprint}")
    print(f"EduLens {version.name} (code {version.code})")
    print(f"APK SHA-256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
