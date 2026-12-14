"""Verify the installed app's actual grade across phone and product server restarts."""

import argparse
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

from . import packaged_app_smoke, packaged_practice, rehearsal_workspace
from .android_package import installed_bytes, stable_apk
from .measure_history import require
from .packaged_practice import PracticeStep
from .rehearsal_server import pair, require_local_adb, serve
from .verification_report import same_json

EXPECTED = {"typedTurns": 13, "scoredAttempts": 3, "answer": "matched", "method": "valid",
            "restoredAfterRestart": True, "correctionIsolated": True,
            "returnVisit": {"reviewedItem": 5, "initialMethod": "guessed_or_unclear", "guidedReview": True,
                            "followUpItem": 6, "comparison": "different", "answer": "matched", "method": "valid",
                            "unflaggedReports": 2},
            "localReplies": 13, "providerCalls": 0, "serverRestartVerified": True}


def _exercise(device, package, on_step):
    # The automated gate precedes the six-job packet. Its storage is always temporary.
    on_step(PracticeStep.SETUP)
    candidate = {"model": "local-practice", "package": package, "rehearsalId": uuid4().hex}
    with TemporaryDirectory(prefix="edulens-local-practice-") as work:
        directory = Path(work) / "fictional"
        workspace = rehearsal_workspace.create(directory, candidate)
        with serve(workspace) as session:
            with pair(device, session.host):
                observed = packaged_practice.exercise(device, package, workspace.keys, session.clients, on_step=on_step)
            on_step(PracticeStep.TELEMETRY)
            stats = session.telemetry()
            local = stats["operations"]["local"]["outcomes"]["success"]
            require(same_json(stats["turns"], EXPECTED["typedTurns"]) and same_json(local, EXPECTED["localReplies"]),
                    "Expected thirteen successful local replies across three practice lessons.")
            saved = session.records()
        on_step(PracticeStep.RESTART)
        with serve(rehearsal_workspace.reopen(directory, candidate)) as returned:
            require(same_json(returned.records(), saved), "A rehearsal record changed when the server restarted.")
        on_step(PracticeStep.RESULT)
        measured = {"localReplies": local, "providerCalls": stats["providerCalls"], "serverRestartVerified": True}
        require(isinstance(observed, dict) and not (observed.keys() & measured.keys()),
                "The phone observation included unexpected server measurements.")
        result = observed | measured
        require(same_json(result, EXPECTED), "Incomplete packaged practice rehearsal.")
    print("Built-in practice passed three lessons, including a family correction, a returning learner's review and server restart.")
    return result


def rehearse(device, package, *, on_step=lambda _: None):
    try:
        return _exercise(device, package, on_step)
    except (KeyError, TypeError, IndexError, OverflowError, RecursionError):
        raise RuntimeError("The local lesson or record service returned unexpected data.") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", required=True, type=Path)
    parser.add_argument("--phone-only", action="store_true", help="require the phone rehearsal application ID")
    options = parser.parse_args(argv)
    try:
        require_local_adb()
        with stable_apk(options.apk) as digest:
            package = packaged_app_smoke.verify_apk(options.apk, phone_only=options.phone_only)
            device = packaged_app_smoke.Emulator()
            with packaged_app_smoke.fresh_install(device, options.apk, package):
                installed_bytes(device, package, digest)
                rehearse(device, package)
                installed_bytes(device, package, digest)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, ET.ParseError, httpx.HTTPError):
        print("Could not verify the packaged practice lesson on a fresh emulator.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
