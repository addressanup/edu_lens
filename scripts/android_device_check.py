"""Observe a verified EduLens APK on an explicitly selected USB Android phone."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

if __package__:
    from .android_package import (
        PACKAGE,
        PHONE_PACKAGE,
        InstalledApkError,
        declared_version,
        installed_bytes,
        packaged_version,
        sdk_tool,
        stable_apk,
        verify_build_contents,
    )
    from .verify_android_signer import check_distribution
else:
    from android_package import (
        PACKAGE,
        PHONE_PACKAGE,
        InstalledApkError,
        declared_version,
        installed_bytes,
        packaged_version,
        sdk_tool,
        stable_apk,
        verify_build_contents,
    )
    from verify_android_signer import check_distribution


class DeviceError(Exception):
    """Operator-facing reason with no serial, path, SDK output or user content."""


def _require(condition, reason):
    if not condition:
        raise DeviceError(reason)


def _one(output, pattern, reason):
    matches = re.findall(pattern, output, re.MULTILINE)
    _require(len(matches) == 1, reason)
    return matches[0]


class Phone:
    def __init__(self, serial, package):
        sdk = os.getenv("ANDROID_HOME") or os.getenv("ANDROID_SDK_ROOT")
        self.adb = shutil.which("adb") or (str(Path(sdk) / "platform-tools" / "adb") if sdk else None)
        _require(self.adb, "Set ANDROID_HOME or add Android platform tools to PATH.")
        self.serial = serial
        self.package = package

    def run(self, *args):
        # Device selection is explicit for every operation, including the transport checks.
        try:
            result = subprocess.run([self.adb, "-s", self.serial, *args], timeout=30, capture_output=True, check=False)
            _require(result.returncode == 0, "Android could not complete a required read on the selected phone.")
            return result.stdout.decode("utf-8").strip()
        except (subprocess.TimeoutExpired, OSError, UnicodeError):
            raise DeviceError("The selected phone did not return a readable diagnostic.") from None

    def configuration(self):
        _require(self.run("get-state") == "device", "The selected phone must be connected and authorized.")
        _require(re.fullmatch(r"usb:[0-9]+(?:[-:/.][0-9]+)*X?", self.run("get-devpath")), "A verifiable USB connection is required.")
        users = self.run("shell", "pm list users | grep -cE '^[[:space:]]*UserInfo[{][0-9]+:'")
        _require(users == "1", "Use a single-user phone without additional profiles to identify the observed app.")
        def prop(name):
            return self.run("shell", "getprop", name)
        _require(prop("sys.boot_completed") == "1", "Wait for the selected phone to finish booting.")
        _require(all(prop(key) in ("", "0") for key in ("ro.kernel.qemu", "ro.boot.qemu")),
                 "The selected target reports emulation or an unrecognized emulator flag.")
        hardware, model = prop("ro.hardware"), prop("ro.product.model")
        virtual = r"goldfish|ranchu|cuttlefish|qemu|emulator|gphone|genymotion|vbox|virtual|^sdk"
        _require(all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+()-]{0,95}", value) and
                     value.casefold() != "unknown" and not re.search(virtual, value, re.IGNORECASE) for value in (hardware, model)),
                 "Android did not identify a supported physical device.")
        serial = self.serial.casefold()
        _require(model.casefold() != serial and (len(serial) < 6 or serial not in model.casefold()),
                 "Android returned an unsuitable product model label.")
        api, abi = prop("ro.build.version.sdk"), prop("ro.product.cpu.abi")
        _require(re.fullmatch(r"[1-9][0-9]{0,2}", api) and int(api) >= 29, "Android API 29 or newer is required.")
        _require(abi in {"arm64-v8a", "armeabi-v7a", "x86", "x86_64", "riscv64"}, "Android reported an unknown ABI.")
        return {"model": model, "androidApi": int(api), "abi": abi}

    def verify_installed(self, version, digest):
        try:
            installed_bytes(self, self.package, digest)
        except InstalledApkError as error:
            raise DeviceError(str(error)) from None
        # Limit the reply on the phone so the package dump's other fields never reach the report.
        fields = self.run("shell", f"dumpsys package {self.package} | grep -E '^[[:space:]]*version(Code|Name)='")
        code = _one(fields, r"^[ \t]*versionCode=([0-9]+)(?=[ \t]|$)", "The installed version code is ambiguous or unavailable.")
        name = _one(fields, r"^[ \t]*versionName=([^\r\n]+)$", "The installed version name is ambiguous or unavailable.")
        _require(code == str(version.code) and name == version.name, "The installed application version differs.")


@dataclass(frozen=True)
class Sample:
    process: int
    stats_since: int
    frames: int
    janky: int
    metrics: dict


SAMPLE_PERIOD_SECONDS = 5
MAX_SAMPLE_INTERVALS = 60


def _observe_window(phone, seconds):
    before = _sample(phone)
    started_utc = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    started = time.monotonic()
    after = before
    peak = before.metrics["appPssKiB"]
    count = 1
    # Schedule against the original start so diagnostic time does not accumulate.
    # Skip overdue intermediate samples and always take an endpoint at the deadline.
    intervals = min(MAX_SAMPLE_INTERVALS, (seconds + SAMPLE_PERIOD_SECONDS - 1) // SAMPLE_PERIOD_SECONDS)
    period = max(SAMPLE_PERIOD_SECONDS, seconds / MAX_SAMPLE_INTERVALS)
    for index in range(1, intervals + 1):
        target = seconds if index == intervals else index * period
        remaining = started + target - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        elif index < intervals:
            continue
        previous = after
        after = _sample(phone)
        _require((previous.process, previous.stats_since) == (after.process, after.stats_since),
                 "The app restarted or its rendering counters were reset.")
        _require(0 <= after.janky - previous.janky <= after.frames - previous.frames,
                 "The rendering counters changed inconsistently.")
        peak = max(peak, after.metrics["appPssKiB"])
        count += 1
    elapsed = time.monotonic() - started
    frames, janky = after.frames - before.frames, after.janky - before.janky
    return {"startedUtc": started_utc, "sampleCount": count, "peakAppPssKiB": peak,
            "requestedSeconds": seconds, "elapsedSeconds": round(elapsed, 3),
            "before": before.metrics, "after": after.metrics, "renderedFrames": frames,
            "jankyFrames": janky, "jankyPercent": round(100 * janky / frames, 2) if frames else None}


def _battery(phone):
    battery = phone.run("shell", "dumpsys battery | grep -E "
                        "'UPDATES STOPPED|^[[:space:]]*(level|scale|temperature|status|present):'")
    _require("UPDATES STOPPED" not in battery, "Android is simulating battery values. Real battery readings are required.")
    present = _one(battery, r"^[ \t]*present:[ \t]*(true|false)$", "Battery presence is unavailable.")
    _require(present == "true", "Android did not report a physical battery.")
    def number(key):
        return int(_one(battery, rf"^[ \t]*{key}:[ \t]*(-?\d+)$", "Required battery values are unavailable."))
    scale, level, temp, status = (number(key) for key in ("scale", "level", "temperature", "status"))
    states = {2: "charging", 3: "discharging", 4: "not charging", 5: "full"}
    _require(0 <= level <= scale and scale > 0 and -500 <= temp <= 1500 and status in states,
             "Android returned an unknown battery reading.")
    return {"batteryPercent": round(100 * level / scale, 2), "batteryTemperatureC": temp / 10, "batteryStatus": states[status]}


def _sample(phone):
    metrics = _battery(phone)
    memory = phone.run("shell", f"dumpsys meminfo -s {phone.package} | grep -E "
                       "'MEMINFO in pid|^[[:space:]]*TOTAL( PSS)?:'")
    mem_pid, mem_package = _one(memory, r"^[ \t]*\*\* MEMINFO in pid ([1-9][0-9]*) \[([^\]\r\n]+)\] \*\*$",
                   "Open the companion in its main process before sampling memory.")
    _require(mem_package == phone.package, "Memory statistics must belong to the selected package.")
    pss = int(_one(memory, r"^[ \t]*TOTAL(?: PSS)?:[ \t]*([0-9]+)(?=[ \t]|$)", "App memory totals are unavailable."))
    _require(pss > 0, "Android reported no app memory.")
    metrics["appPssKiB"] = pss
    graphics = phone.run("shell", f"dumpsys gfxinfo {phone.package} | grep -E "
                         "'Graphics info for pid|^[[:space:]]*(Stats since|Total frames rendered|Janky frames):'")
    gfx_pid, gfx_package = _one(graphics, r"^[ \t]*\*\* Graphics info for pid ([1-9][0-9]*) \[([^\]\r\n]+)\] \*\*$",
                   "App rendering statistics are unavailable.")
    _require(gfx_package == phone.package, "Rendering statistics must belong to the selected package.")
    _require(gfx_pid == mem_pid, "The companion process changed during the sample.")
    epoch = _one(graphics, r"^[ \t]*Stats since:[ \t]*(\d+)ns$", "The frame counter epoch is unavailable.")
    frames = int(_one(graphics, r"^[ \t]*Total frames rendered:[ \t]*(\d+)$", "Frame totals are unavailable."))
    janky = int(_one(graphics, r"^[ \t]*Janky frames:[ \t]*([0-9]+)(?=[ \t]|$)", "Janky frame totals are unavailable."))
    _require(janky <= frames, "Android returned inconsistent frame counters.")
    return Sample(int(mem_pid), int(epoch), frames, janky, metrics)


def verify_candidate(apk, expected, phone_only):
    if phone_only:
        _require(expected is None, "The release certificate pin applies only to distribution builds.")
        try:
            with stable_apk(apk) as digest:
                result = subprocess.run([sdk_tool("apksigner"), "verify", str(apk)], timeout=60,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
                _require(result.returncode == 0, "The local phone rehearsal APK signature could not be verified.")
                version = packaged_version(apk, package=PHONE_PACKAGE)
                verify_build_contents(apk)
                _require(version == declared_version(), "The local phone rehearsal version differs from this checkout.")
        except (ValueError, OSError, RuntimeError, EOFError, subprocess.SubprocessError):
            raise DeviceError("The local phone rehearsal APK could not be verified against this checkout.") from None
        return None, version, digest

    _require(bool(expected), "Supply the trusted release certificate pin with --expected-sha256.")
    try:
        return check_distribution(apk, expected, glasses=True)
    except (ValueError, OSError, subprocess.SubprocessError):
        raise DeviceError("The local glasses distribution check failed. Check the APK, SDK, source version and release settings.") from None


def _trial_details(protocol, server_revision, seconds, phone_only):
    if protocol is None and server_revision is None:
        return None
    _require(protocol is not None and server_revision is not None,
             "Supply the protocol and server revision together for a repeated trial.")
    _require(isinstance(server_revision, str) and re.fullmatch(r"[0-9a-f]{40}", server_revision),
             "Use the full lowercase Git revision of the rehearsal server.")
    try:
        # Standalone readings and the installed-version check require only the standard library.
        if __package__:
            from .device_protocol import load_protocol
        else:
            from device_protocol import load_protocol
        details = load_protocol(protocol)
    except ImportError:
        raise DeviceError("Install the project's Python dependencies to use a trial protocol.") from None
    except (OSError, ValueError):
        raise DeviceError("The rehearsal protocol could not be read or validated.") from None
    _require(seconds == details["seconds"], "The capture duration must match the rehearsal protocol.")
    _require(not phone_only or details["mode"] == "phone", "A glasses rehearsal requires the companion with glasses support.")
    return {**details, "serverRevision": server_revision}


def observe(apk, serial, expected, seconds, *, phone_only=False, protocol=None, server_revision=None):
    _require(re.fullmatch(r"[A-Za-z0-9][\w.-]{0,127}", serial, re.ASCII) and not serial.startswith("emulator-"),
             "Specify a physical phone's USB serial.")
    _require(type(seconds) is int and 1 <= seconds <= 86400, "Choose an observation time from 1 to 86400 seconds.")
    # Complete all local checks before executing any adb command.
    trial = _trial_details(protocol, server_revision, seconds, phone_only)
    certificate, version, digest = verify_candidate(apk, expected, phone_only)
    package = PHONE_PACKAGE if phone_only else PACKAGE
    phone = Phone(serial, package)
    configuration = phone.configuration()
    phone.verify_installed(version, digest)
    observation = _observe_window(phone, seconds)
    if trial is not None:
        observation["trial"] = trial
    _require(configuration == phone.configuration(), "The device configuration changed during observation.")
    phone.verify_installed(version, digest)
    return {"format": 2, "captureId": str(uuid4()),
            "scope": "phone-only-local" if phone_only else "dual-mode-distribution",
            "package": package, "device": configuration, "versionName": version.name, "versionCode": version.code,
            "apkSha256": digest, "signerSha256": certificate, **observation}


class DeviceArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse ordinarily repeats rejected input, which can include the selected serial.
        self.print_usage(sys.stderr)
        self.exit(2, "Invalid arguments. Use --help for the required inputs.\n")


def main(argv=None):
    parser = DeviceArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--serial", required=True, help="explicit USB target")
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--expected-sha256", help="trusted distribution signing certificate SHA-256")
    scope.add_argument("--phone-only", action="store_true", help="measure the local phone rehearsal build")
    parser.add_argument("--seconds", type=int, default=30, help="duration of the sampled observation (default 30)")
    parser.add_argument("--protocol", type=Path, help="protocol file for a repeated rehearsal")
    parser.add_argument("--server-revision", help="full lowercase Git revision of the rehearsal server")
    args = parser.parse_args(argv)
    try:
        result = observe(args.apk, args.serial, args.expected_sha256, args.seconds, phone_only=args.phone_only,
                         protocol=args.protocol, server_revision=args.server_revision)
    except DeviceError as error:
        print(str(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Observation interrupted.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
