"""Pair one test device with the product server and two private, disposable records."""

import os
import re
from contextlib import contextmanager
from dataclasses import dataclass

import httpx

from src.ai.telemetry import TOKEN_CATEGORIES

from .local_server import local_server
from .measure_history import learner_client, sync

DEVICE_PORT = "tcp:8000"


class RehearsalError(RuntimeError):
    """A fixed operator message, without record data, paths or device identifiers."""


def require_local_adb():
    # Reverse forwarding ends at the ADB server, which can be on another machine.
    address = os.getenv("ANDROID_ADB_SERVER_ADDRESS", "")
    endpoint = os.getenv("ADB_SERVER_SOCKET", "")
    if (address not in ("", "127.0.0.1", "localhost", "::1")
            or endpoint and not re.fullmatch(r"tcp:(?:(?:127\.0\.0\.1|localhost|\[::1\]):)?[0-9]+", endpoint)):
        raise RehearsalError("Use an Android debug server on this computer for local practice.")


def forwarded_to(device):
    """Return only the mapping for EduLens. Other device connections are out of scope."""
    matches = []
    for line in device.run("reverse", "--list").splitlines():
        fields = line.split()
        if len(fields) < 2:
            raise RehearsalError("Could not verify the existing Android connections.")
        if fields[-2] == DEVICE_PORT:
            matches.append(fields[-1])
    if len(matches) > 1:
        raise RehearsalError("The Android lesson port has more than one destination.")
    return matches[0] if matches else None


def require_free_port(device):
    if forwarded_to(device) is not None:
        raise RehearsalError("The device already has a lesson connection. End that session first.")


@contextmanager
def pair(device, host):
    """Never displace an existing server or remove a mapping that another operator changed."""
    require_local_adb()
    require_free_port(device)
    match = re.fullmatch(r"127\.0\.0\.1:([1-9]\d{0,4})", host)
    if not match or int(match[1]) > 65535:
        raise RehearsalError("Expected an isolated local lesson server.")
    target = "tcp:" + match[1]
    try:
        # ADB may install the mapping but lose the acknowledgement.
        device.run("reverse", "--no-rebind", DEVICE_PORT, target)
        if forwarded_to(device) != target:
            raise RehearsalError("The rehearsal connection could not be verified.")
        yield target
    finally:
        if forwarded_to(device) == target:
            device.run("reverse", "--remove", DEVICE_PORT)
            if forwarded_to(device) == target:
                raise RehearsalError("The Android rehearsal connection is still active.")


@dataclass(frozen=True, repr=False)
class Session:
    host: str
    clients: tuple[httpx.Client, httpx.Client]

    def telemetry(self):
        # Health is deliberately reported as degraded by an EduLens server without a model key.
        response = httpx.get(f"http://{self.host}/health", trust_env=False, timeout=4)
        response.raise_for_status()
        health = response.json()
        telemetry = health.get("telemetry") if isinstance(health, dict) else None
        counts = telemetry.get("pricedTokenCounts") if isinstance(telemetry, dict) else None
        if (not isinstance(counts, dict) or set(counts) != set(TOKEN_CATEGORIES)
                or any(type(n) is not int or n != 0 for n in counts.values())
                or type(telemetry.get("estimatedUsd")) not in (int, float) or telemetry["estimatedUsd"] != 0
                or health.get("glasses_key_configured") is not False
                or health.get("status") != "degraded"
                or any(type(telemetry.get(key)) is not int or telemetry[key] != 0
                       for key in ("providerCalls", "unpricedCalls", "pricedTokens"))):
            raise RehearsalError("Could not verify that the live tutor is disabled. End the lesson.")
        return telemetry

    def records(self):
        # Read-only sync at the API level. The first check establishes each empty sync cursor.
        states = tuple(sync(client)[0] for client in self.clients)
        if (not all(isinstance(state, dict) and state.get("fullSnapshot") is True
                    and type(state.get("format")) is int and state["format"] == 4
                    and type(state.get("cursor")) is int and state["cursor"] >= 0
                    and isinstance(state.get("syncToken"), str) and re.fullmatch("[0-9a-f]{32}", state["syncToken"])
                    for state in states)
                or states[0]["syncToken"] == states[1]["syncToken"]):
            raise RehearsalError("Could not verify two independent rehearsal records.")
        return states


@contextmanager
def serve(workspace):
    """Use the unmodified app, with a fresh loopback port and the operator's isolated workspace."""
    with (
        workspace.lock(),
        local_server(private=True, EDULENS_RECORD_DB=str(workspace.database), EDULENS_RECORD_KEY_HASHES=workspace.key_hashes,
                     OPENAI_API_KEY="", EDULENS_REALTIME_MODEL="", PYTHON_DOTENV_DISABLED="1") as host,
        learner_client(host, workspace.keys[0]) as first,
        learner_client(host, workspace.keys[1]) as second,
    ):
        session = Session(host, (first, second))
        session.telemetry()
        session.records()
        yield session
