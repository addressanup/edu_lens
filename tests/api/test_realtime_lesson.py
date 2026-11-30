import asyncio
import json
from contextlib import aclosing

import pytest
from websockets.asyncio.server import serve

from src.ai.llm_service import LLMMessage
from src.ai.realtime_lesson import MODEL, REALTIME_URL, RealtimeLesson
from src.api.glasses import TEACH


def test_glasses_configuration_is_independent_of_browser_tutor(monkeypatch):
    from fastapi.testclient import TestClient
    from src.api import main

    monkeypatch.setattr(main, "tutor_engine", None)
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    client = TestClient(main.app)
    health = client.get("/health").json()
    assert health["glasses_key_configured"] and health["glasses_model"] == MODEL
    assert health["status"] == "healthy" and not health["vision_available"]
    monkeypatch.delenv("OPENAI_API_KEY")
    assert client.get("/health").json()["status"] == "degraded"


@pytest.mark.asyncio
async def test_two_questions_share_a_connection_with_only_selected_images_and_heard_history():
    requests = []
    connections = []

    async def model(ws):
        connections.append((ws.request.path, ws.request.headers["Authorization"]))
        async for raw in ws:
            requests.append(json.loads(raw))
            await ws.send(json.dumps({"type": "response.output_text.delta", "delta": '{"say":"Ask how many."}'}))
            await ws.send(json.dumps({"type": "response.done", "response": {"status": "completed"}}))

    async with serve(model, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        assert REALTIME_URL == f"wss://api.openai.com/v1/realtime?model={MODEL}"
        async with aclosing(RealtimeLesson("fixture", f"ws://127.0.0.1:{port}/v1/realtime?model={MODEL}")) as tutor:
            history = []
            for question in ["How can I help?", "What comes next?"]:
                chunks = [part async for part in tutor.stream_lesson(question, ["QUJD", "REVG"], history, TEACH)]
                assert chunks == ['{"say":"Ask how many."}']
                history.extend([LLMMessage("user", question), LLMMessage("assistant", "Ask how many.")])
    assert connections == [(f"/v1/realtime?model={MODEL}", "Bearer fixture")]
    first, second = requests
    assert first["type"] == "response.create"
    params = first["response"]
    assert params["conversation"] == "none" and params["output_modalities"] == ["text"]
    assert "When a student asks for help" in params["instructions"] and "Never request names" in params["instructions"]
    user, = params["input"]
    assert user["content"] == [{"type": "input_text", "text": "How can I help?"},
                               {"type": "input_image", "image_url": "data:image/jpeg;base64,QUJD"},
                               {"type": "input_image", "image_url": "data:image/jpeg;base64,REVG"}]
    turns = second["response"]["input"]
    assert [item["role"] for item in turns] == ["user", "assistant", "user"]
    assert turns[0]["content"] == user["content"][:1]
    assert turns[1]["content"] == [{"type": "output_text", "text": "Ask how many."}]


@pytest.mark.asyncio
@pytest.mark.parametrize("ending", ["interrupt", "incomplete", "error", "disconnect"])
async def test_unfinished_turn_closes_model_connection_and_next_turn_recovers(ending):
    closed = asyncio.Event()
    calls = []

    async def model(ws):
        await ws.recv()
        calls.append(ws)
        try:
            if len(calls) == 2:
                await ws.send(json.dumps({"type": "response.done", "response": {"status": "completed"}}))
            elif ending == "interrupt":
                await ws.send(json.dumps({"type": "response.output_text.delta", "delta": "unfinished sentence"}))
            elif ending == "error":
                await ws.send(json.dumps({"type": "error"}))
            elif ending == "incomplete":
                await ws.send(json.dumps({"type": "response.done", "response": {"status": "incomplete"}}))
            else:
                await ws.close()
            await ws.wait_closed()
        finally:
            closed.set()

    async with serve(model, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        async with aclosing(RealtimeLesson("fixture", f"ws://127.0.0.1:{port}")) as tutor:
            stream = tutor.stream_lesson("First question", [], [], TEACH)
            if ending == "interrupt":
                assert await anext(stream) == "unfinished sentence"
                await stream.aclose()
            else:
                with pytest.raises((RuntimeError, ConnectionError)):
                    await anext(stream)
            await asyncio.wait_for(closed.wait(), 1)
            assert [chunk async for chunk in tutor.stream_lesson("New question", [], [], TEACH)] == []
    assert len(calls) == 2
