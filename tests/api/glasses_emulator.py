"""Local tutor fixture for WearableLessonTest's real WebSocket and video-decoder run."""

import base64
import json
from contextlib import aclosing
from io import BytesIO

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from PIL import Image

from src.ai.realtime_lesson import MODEL, RealtimeLesson
from src.ai.fraction_lesson import PAGE_READER
from src.api.glasses import lesson_tutor, router

app = FastAPI()
app.include_router(router)


async def local_tutor(ws: WebSocket):
    port = ws.scope["server"][1]
    async with aclosing(RealtimeLesson("local-test", f"ws://127.0.0.1:{port}/model?model={MODEL}")) as tutor:
        yield tutor


app.dependency_overrides[lesson_tutor] = local_tutor


@app.websocket("/model")
async def simulated_model(ws: WebSocket):
    await ws.accept()
    assert ws.query_params["model"] == MODEL
    assert ws.headers["authorization"] == "Bearer local-test"
    try:
        while True:
            event = await ws.receive_json()
            response = event["response"]
            assert event["type"] == "response.create" and response["output_modalities"] == ["text"]
            query, *images = response["input"][-1]["content"]
            question = query["text"]
            assert 1 <= len(images) <= 3
            if "after looking" in question.lower():
                assert len(images) >= 2
            data = images[-1]["image_url"].split(",", 1)[1]
            with Image.open(BytesIO(base64.b64decode(data))) as page:
                assert page.size == (320, 240)
                assert max(page.getpixel((80, 51))) < 70 and min(page.getpixel((12, 216))) > 185
            if response["instructions"] == PAGE_READER:
                assert "half" in question.lower() and "quarters" in question.lower()
                lines = [{"page": "halves_quarters"}]
            else:
                assert "directly to the student" in response["instructions"] and "next step" in question.lower()
                lines = [{"say": "Splitting both halves gives four equal pieces."}]
            for line in lines:
                await ws.send_json({"type": "response.output_text.delta", "delta": json.dumps(line) + "\n"})
            await ws.send_json({"type": "response.done", "response": {"status": "completed"}})
    except WebSocketDisconnect:
        pass
