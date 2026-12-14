"""Run isolated Python and mobile checks and verify both test runners' results."""
import argparse
import os
import platform
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .check_fast_results import counts
from .local_server import ROOT
from .verification_report import run_gate


def verify(summary):
    model = os.getenv("EDULENS_REALTIME_MODEL") or "gpt-realtime-2.1"
    if model not in {"gpt-realtime-2.1", "gpt-realtime-2.1-mini"}:
        raise ValueError("Unknown test model.")
    summary.update(model=model, python=platform.python_version())
    env = os.environ | {
        "EDULENS_REALTIME_MODEL": model, "OPENAI_API_KEY": "", "EDULENS_RECORD_DB": "",
        "EDULENS_RECORD_KEY_HASHES": "", "PYTHON_DOTENV_DISABLED": "1", "EXPO_NO_DOTENV": "1",
        "EXPO_NO_TELEMETRY": "1", "CI": "1", "PYTEST_ADDOPTS": "",
    }
    with TemporaryDirectory(prefix="edulens-fast-") as directory:
        xml = Path(directory) / "pytest.xml"
        js = Path(directory) / "jest.json"
        summary["stage"] = "pytest"
        subprocess.run([sys.executable, "-m", "pytest", "tests/", "-q", "--no-cov", f"--junitxml={xml}"],
                       cwd=ROOT, env=env, check=True)
        summary["stage"] = "ruff"
        subprocess.run([sys.executable, "-m", "ruff", "check", "--isolated", "src", "scripts", "tests"],
                       cwd=ROOT, env=env, check=True)
        summary["stage"] = "typescript"
        subprocess.run(["npm", "run", "typecheck"], cwd=ROOT / "mobile", env=env, check=True)
        summary["stage"] = "jest"
        subprocess.run(["npm", "test", "--", "--json", "--outputFile", str(js)],
                       cwd=ROOT / "mobile", env=env, check=True)
        summary["stage"] = "verify-counts"
        summary.update(counts(xml, js))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="new file for the sanitized result")
    args = parser.parse_args(argv)
    return run_gate(args.report, "simulated", verify)


if __name__ == "__main__":
    raise SystemExit(main())
