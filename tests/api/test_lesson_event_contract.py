"""The Python producer half of the traces also replayed by LessonScoreContractTest."""

import asyncio
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocket, WebSocketDisconnect

from src.api import glasses

CONTRACT = json.loads((Path(__file__).parents[1] / "fixtures/lesson_events/score_events_v1.json").read_text())


@pytest.mark.parametrize("trace", CONTRACT["traces"], ids=lambda trace: trace["name"])
def test_live_endpoint_score_trace(trace, monkeypatch):
    assert CONTRACT["version"] == 1
    app = FastAPI()
    app.include_router(glasses.router)
    app.dependency_overrides[glasses.lesson_tutor] = lambda: None
    observed = {}
    with (TestClient(app, client=("127.0.0.1", 12345)) as client,
          client.websocket_connect("/api/v1/glasses/live") as ws):
        start = {"type": "start", "lesson": "fractions"}
        if "now" in trace:
            monkeypatch.setattr("src.ai.fraction_lesson._milliseconds", lambda: trace["now"])
        start.update({key: trace[key] for key in ("source", "scoreVersion", "lastAttempts") if key in trace})
        ws.send_json(start)
        assert ws.receive_json() == {"type": "ready"}

        for operation, *args in trace["steps"]:
            if operation == "ask":
                turn = args[0]
                ws.send_json({"type": "ask", "id": turn, "text": CONTRACT["questions"][str(turn)]})
            elif operation in {"deliver", "hold", "disconnect"}:
                name = args[0]
                observed[name] = ws.receive_json()
                assert observed[name] == CONTRACT["events"][name]
                if operation == "disconnect":
                    ws.close()
            elif operation == "cancel":
                ws.send_json({"type": "cancel"})
            elif operation == "end":
                ws.send_json({"type": "end"})
                with pytest.raises(WebSocketDisconnect) as closed:
                    ws.receive_json()
                assert closed.value.code == 1000
            elif operation == "repeat":
                # A proxy may redeliver a packet only after the endpoint produced it.
                assert args[0] in observed
            elif operation == "inject":
                # Historical or malformed peers are exercised on the Android receiver.
                assert args[0] in CONTRACT["injected"]
            elif operation == "expect":
                assert args[0] in CONTRACT["states"]
            else:
                pytest.fail(f"Unknown contract operation {operation}")


@pytest.mark.asyncio
@pytest.mark.parametrize(("turn", "score"), [(2, "answer"), (3, "method")])
@pytest.mark.parametrize("interrupt", ["cancel", "ask", "end"])
async def test_score_is_sent_before_a_buffered_interruption(turn, score, interrupt):
    # A buffered ASGI receive returns immediately. A newly scheduled delivery task
    # cannot assume it will run before the endpoint consumes the next control.
    incoming = asyncio.Queue()
    incoming.put_nowait({"type": "websocket.connect"})
    packets = []

    def queue(kind, **fields):
        incoming.put_nowait({"type": "websocket.receive", "text": json.dumps(dict(type=kind, **fields))})

    def ask(number):
        queue("ask", id=number, text=CONTRACT["questions"][str(number)])

    async def send(message):
        if message["type"] != "websocket.send":
            return
        packet = json.loads(message["text"])
        packets.append(packet)
        if packet["type"] == "ready":
            ask(1)
        elif packet["type"] == "done" and packet["id"] < turn:
            next_turn = packet["id"] + 1
            ask(next_turn)
            if next_turn == turn:
                if interrupt == "ask":
                    ask(turn + 1)
                elif interrupt == "cancel":
                    queue("cancel")
                queue("end")

    queue("start", lesson="math")
    ws = WebSocket({"type": "websocket", "client": ("127.0.0.1", 12345), "headers": []}, incoming.get, send)
    await asyncio.wait_for(glasses.live_lesson(ws, tutor=None), timeout=3)
    assert [p for p in packets if p.get("id") == turn] == [CONTRACT["events"][score]]
    if interrupt == "ask":
        next_score = "method" if turn == 2 else "nextOffer"
        assert [p for p in packets if p.get("id") == turn + 1] == [CONTRACT["events"][next_score]]
