"""Only temporary synthetic records and a loopback product service are used here."""
import hashlib

import httpx
import pytest

from scripts import rehearsal_server as server
from scripts import rehearsal_workspace as store
from scripts.measure_history import ENDPOINT, report, sync
from scripts.verification_report import same_json
from src.ai.telemetry import TOKEN_CATEGORIES, Metrics


def test_private_product_server_ignores_parent_settings_and_preserves_separate_saves(tmp_path, monkeypatch, capfd):
    parent_key = "ab" * 24
    parent_db = tmp_path / "parent.sqlite3"
    parent_db.write_bytes(b"unrelated synthetic parent data")
    monkeypatch.setenv("EDULENS_RECORD_DB", str(parent_db))
    monkeypatch.setenv("EDULENS_RECORD_KEY_HASHES", hashlib.sha256(parent_key.encode()).hexdigest())
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-unusable-provider-key")
    monkeypatch.setenv("UVICORN_PORT", "invalid-inherited-port")
    monkeypatch.setenv("UVICORN_ENV_FILE", str(tmp_path / "nonexistent-parent.env"))
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    folder = tmp_path / "fixture"
    candidate = {"model": "local-practice", "rehearsalId": "6" * 32}
    workspace = store.create(folder, candidate)
    first, second = report(0), report(1)
    second["lessonId"] = first["lessonId"]  # Only the learner key distinguishes these two rows.
    with server.serve(workspace) as session:
        assert session.host.startswith("127.0.0.1:")
        assert all(s["entries"] == [] for s in session.records())
        assert session.telemetry()["providerCalls"] == 0
        rejected = session.clients[0].post(ENDPOINT, json={}, headers={"Authorization": "Bearer " + parent_key})
        assert rejected.status_code == 401
        sync(session.clients[0], entries=[first])
        sync(session.clients[1], entries=[second], flagged=[second["lessonId"]])
        saved = session.records()
        assert same_json(saved[0]["entries"], [first]) and saved[0]["flagged"] == []
        assert same_json(saved[1]["entries"], [second]) and saved[1]["flagged"] == [second["lessonId"]]
        assert saved[0]["syncToken"] != saved[1]["syncToken"]
    assert all(client.is_closed for client in session.clients)
    with server.serve(store.reopen(folder, candidate)) as reopened:
        assert same_json(reopened.records(), saved)
        assert reopened.telemetry()["turns"] == 0
    assert parent_db.read_bytes() == b"unrelated synthetic parent data"
    out, err = capfd.readouterr()
    assert all(value not in out + err for value in (*workspace.keys, parent_key, "synthetic-unusable-provider-key"))


@pytest.mark.parametrize(("field", "bad"), [
    ("providerCalls", 1), ("providerCalls", False), ("providerCalls", None),
    ("unpricedCalls", -1), ("pricedTokens", 0.0), ("pricedTokens", "0"),
    ("estimatedUsd", 0.001), ("estimatedUsd", "0"), ("estimatedUsd", False), ("estimatedUsd", None),
    ("pricedTokenCounts", {}), ("pricedTokenCounts", None),
    *(("pricedTokenCounts", dict.fromkeys(TOKEN_CATEGORIES, 0) | {name: 1}) for name in TOKEN_CATEGORIES),
    ("pricedTokenCounts", dict.fromkeys(TOKEN_CATEGORIES, False)),
    ("pricedTokenCounts", dict.fromkeys(TOKEN_CATEGORIES, 0.0)),
    ("glasses_key_configured", True), ("status", "healthy"),
])
def test_rejects_missing_malformed_or_contradictory_provider_telemetry(monkeypatch, field, bad):
    payload = {"glasses_key_configured": False, "status": "degraded", "telemetry": Metrics().snapshot()}
    fields = payload if field in ("glasses_key_configured", "status") else payload["telemetry"]
    if bad is None:
        del fields[field]
    else:
        fields[field] = bad
    response = httpx.Response(200, json=payload, request=httpx.Request("GET", "http://127.0.0.1:1/health"))
    monkeypatch.setattr(server.httpx, "get", lambda *args, **kwargs: response)
    with pytest.raises(server.RehearsalError):
        server.Session("127.0.0.1:1", ()).telemetry()


@pytest.mark.parametrize("change", [
    {"format": 4.0}, {"fullSnapshot": 1}, {"syncToken": "malformed"}, {"syncToken": "1" * 32},
    {"cursor": -1}, {"cursor": True}, {"cursor": 0.0},
])
def test_accepts_only_independent_full_snapshots_with_integer_cursors(monkeypatch, change):
    first = {"format": 4, "fullSnapshot": True, "syncToken": "1" * 32, "cursor": 0}
    second = first | {"syncToken": "2" * 32} | change
    monkeypatch.setattr(server, "sync", lambda client: (client, None))
    with pytest.raises(server.RehearsalError):
        server.Session("127.0.0.1:1", (first, second)).records()


class ReversePorts:
    def __init__(self):
        self.mapping = {"tcp:7000": "tcp:30000"}
        self.changes = []

    def run(self, cmd, action, *ports):
        assert cmd == "reverse"
        if action == "--list":
            return "\n".join(f"test-transport {a} {b}" for a, b in self.mapping.items())
        self.changes.append((action, *ports))
        if action == "--no-rebind":
            assert ports[0] not in self.mapping
            self.mapping[ports[0]] = ports[1]
        else:
            assert action == "--remove"
            del self.mapping[ports[0]]


@pytest.mark.parametrize("replacement", [None, "tcp:54321"])
def test_pair_cleans_up_after_an_error_only_while_its_mapping_is_current(replacement):
    device = ReversePorts()
    with pytest.raises(RuntimeError, match="ended early"), server.pair(device, "127.0.0.1:51234") as target:
        assert target == device.mapping[server.DEVICE_PORT] == "tcp:51234"
        if replacement:
            device.mapping[server.DEVICE_PORT] = replacement
        raise RuntimeError("ended early")
    assert device.mapping["tcp:7000"] == "tcp:30000"
    assert device.mapping.get(server.DEVICE_PORT) == replacement
    expected = [("--no-rebind", server.DEVICE_PORT, "tcp:51234")]
    assert device.changes == (expected if replacement else expected + [("--remove", server.DEVICE_PORT)])


def test_busy_lesson_port_is_preserved():
    device = ReversePorts()
    device.mapping[server.DEVICE_PORT] = "tcp:30001"
    with pytest.raises(server.RehearsalError, match="already"), server.pair(device, "127.0.0.1:51234"):
        pytest.fail("Replaced an existing lesson connection")
    assert not device.changes and device.mapping[server.DEVICE_PORT] == "tcp:30001"


def test_pair_recovers_its_mapping_when_adb_loses_the_creation_acknowledgment():
    class LostAcknowledgment(ReversePorts):
        def run(self, cmd, action, *ports):
            result = super().run(cmd, action, *ports)
            if action == "--no-rebind":
                raise RuntimeError("creation acknowledgment lost")
            return result

    device = LostAcknowledgment()
    with pytest.raises(RuntimeError, match="acknowledgment lost"), server.pair(device, "127.0.0.1:51234"):
        pytest.fail("Started a lesson without confirmed pairing")
    assert device.mapping == {"tcp:7000": "tcp:30000"}
