"""Boundaries of the shipped service and the offline tools that reuse its rules."""

import ast
import json
import subprocess
import sys
from collections import Counter
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

import pytest
from fastapi.routing import APIRoute, APIWebSocketRoute
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

ROOT = Path(__file__).resolve().parents[2]
LIVE = "/api/v1/glasses/live"
SYNC = "/api/v1/learning-record/sync"


def test_only_three_product_routes():
    from src.api import glasses, learning_records, main

    # Count registrations, including duplicates and routes excluded from OpenAPI.
    registrations = []
    for route in main.app.routes:
        if isinstance(route, APIWebSocketRoute):
            registrations.append(("WS", route.path, route.endpoint))
        else:
            assert isinstance(route, APIRoute), f"Unexpected app mount or route: {route}"
            registrations.extend((method, route.path, route.endpoint) for method in route.methods)
    assert Counter(registrations) == Counter([
        ("GET", "/health", main.health),
        ("POST", SYNC, learning_records.sync),
        ("WS", LIVE, glasses.live_lesson),
    ])


def test_product_does_not_serve_other_clients_or_protocols():
    from src.api.main import app

    with TestClient(app, client=("127.0.0.1", 12345), follow_redirects=False) as client:
        for path in (LIVE, "/api/v1/children", "/admin", "/dashboard", "/demo", "/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 404, path
        assert client.get(SYNC).status_code == 405
        assert client.post("/health").status_code == 405
        for path in ("/health", SYNC, "/ws/parent", "/ws/observe"):
            with pytest.raises(WebSocketDisconnect), client.websocket_connect(path):
                pass


def _imports(path, modules):
    package = ".".join(path.parent.relative_to(ROOT).parts)
    for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
        if isinstance(node, ast.Import):
            yield from (item.name for item in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            for item in node.names:
                # A local import can name a submodule or an object inside it.
                name = f"{base}.{item.name}"
                yield name if name in modules else base


def test_backend_has_no_import_cycles_or_dependencies_on_dev_tools():
    sources = {}
    for path in (ROOT / "src").rglob("*.py"):
        module = path.parent if path.name == "__init__.py" else path.with_suffix("")
        sources[".".join(module.relative_to(ROOT).parts)] = path
    graph = TopologicalSorter()
    for module, path in sources.items():
        imports = set(_imports(path, sources))
        forbidden = {"scripts", "tests", "pytest", "mobile"}
        if module == "src.ai" or module.startswith("src.ai."):
            forbidden.update({"src.api", "fastapi", "starlette", "sqlite3", "PIL", "av"})
            if module != "src.ai.realtime_lesson":
                forbidden.update({"src.ai.realtime_lesson", "websockets"})
        for prefix in forbidden:
            assert not any(name == prefix or name.startswith(prefix + ".") for name in imports), (
                f"{module} must not depend on {prefix}"
            )
        graph.add(module, *imports.intersection(sources))
    graph.prepare()  # CycleError includes the offending dependency chain.


LIVE_TUTOR = {"src.ai.realtime_lesson", "src.api.glasses", "websockets", "av", "PIL"}
WEB = {"fastapi", "starlette", "src.api.main", "src.api.learning_records"}


EXCLUDED = {
    "src.ai.fraction_lesson": LIVE_TUTOR | WEB | {"sqlite3", "src.api"},
    "src.ai.guidance": LIVE_TUTOR | WEB | {"sqlite3", "src.api"},
    "src.api.record_models": LIVE_TUTOR | WEB | {"sqlite3", "src.api.record_store"},
    "src.api.record_store": LIVE_TUTOR | WEB | {"src.ai.catalog"},
    "scripts.check_record_backup": LIVE_TUTOR | WEB,
    "src.api.learning_records": LIVE_TUTOR | {"src.api.main"},
}


@pytest.mark.parametrize("module", EXCLUDED)
def test_imports_stay_independent(module):
    # pytest collection has already imported the whole service. Check the actual
    # transitive dependencies of each entry point in its own interpreter.
    probe = """
import importlib, json, sys
sys.path.insert(0, sys.argv[1])
before = set(sys.modules)
importlib.import_module(sys.argv[2])
print(json.dumps(sorted(set(sys.modules) - before)))
"""
    imported = subprocess.check_output(
        [sys.executable, "-I", "-B", "-c", probe, str(ROOT), module], text=True, timeout=30
    )
    unexpected = EXCLUDED[module].intersection(json.loads(imported))
    assert not unexpected, f"{module} loaded {sorted(unexpected)}"
