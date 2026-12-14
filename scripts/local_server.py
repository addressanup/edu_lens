"""Start an isolated instance of the product on an OS-assigned loopback port."""
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
loopback = build_opener(ProxyHandler({}))


@contextmanager
def local_server(*, application="src.api.main:app", ready_path="/health", private=False, **environment):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        address = f"127.0.0.1:{listener.getsockname()[1]}"
        fd = listener.fileno()
        # Benchmarks may use the configured model, but may never open or migrate a
        # real record database. Rehearsals pass their own disposable location.
        # A private rehearsal must not inherit credentials, proxy settings, or Uvicorn
        # overrides (including a different listener, env file, workers or logging).
        inherited = os.environ if not private else {
            key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR") if key in os.environ
        }
        isolated = {"EDULENS_RECORD_DB": "", "EDULENS_RECORD_KEY_HASHES": ""}
        output = subprocess.DEVNULL if private else None
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", application, "--fd", str(fd),
             "--no-access-log", "--no-proxy-headers", "--ws-max-size", "524288", "--log-level", "error"],
            cwd=ROOT, env=inherited | isolated | environment, pass_fds=(fd,), stdout=output, stderr=output,
        )
        try:
            deadline = time.monotonic() + 15
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    with loopback.open(f"http://{address}{ready_path}", timeout=0.5) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    continue
            else:
                raise RuntimeError("Local lesson server did not start")
            yield address
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
