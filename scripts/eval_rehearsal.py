"""Local protocol fixture for exercising the evaluation runner without a provider or key.

This ASGI application is separate from the product server. It recognizes only the
committed synthetic images and emits scripted responses with invented token counts.
"""

import hashlib
import json
from contextlib import aclosing
from functools import lru_cache
from io import BytesIO

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from PIL import Image, ImageOps

from scripts import eval_pages, eval_session
from scripts.eval_evidence import fixture_path, read_manifest
from scripts.local_server import ROOT
from src.ai.fraction_lesson import PAGE_READER
from src.ai.realtime_lesson import RealtimeLesson, configured_model
from src.ai.telemetry import metrics
from src.api import glasses
from src.api.access import local_native

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(glasses.router)
PAGES = ROOT / "data/eval/pages"


def _digest(encoded):
    return hashlib.sha256(encoded.encode("ascii")).digest()


@lru_cache(maxsize=1)
def _fixtures():
    """Match the images that reached the provider, independently of request order."""
    result = {}
    for case in read_manifest(PAGES):
        path = fixture_path(PAGES, case["file"])
        for frame in [path.read_bytes(), *eval_session.varied_views(path)]:
            with Image.open(BytesIO(frame)) as image:
                encoded = glasses.encode_page(ImageOps.exif_transpose(image).convert("RGB"))
            digest = _digest(encoded)
            if result.setdefault(digest, case) != case:
                raise ValueError("Two worksheets have identical views.")
    return result


@app.get("/health")
def health():
    return {"evaluationMode": "simulated", "glasses_key_configured": False,
            "glasses_model": configured_model(), "telemetry": metrics.snapshot()}


async def _local_tutor(ws: WebSocket):
    # Use the bound loopback port, never a request Host header, key or remote URL.
    port = ws.scope["server"][1]
    async with aclosing(RealtimeLesson("fixture", f"ws://127.0.0.1:{port}/simulator")) as tutor:
        yield tutor


app.dependency_overrides[glasses.lesson_tutor] = _local_tutor


class ScriptedLesson:
    def __init__(self):
        self.current = None
        self.exchange = []
        self.prompts = ()

    def reply(self, request):
        data = request["response"]
        if (request["type"] != "response.create" or data["conversation"] != "none"
                or data["output_modalities"] != ["text"] or data["max_output_tokens"] != 1000):
            raise ValueError("Unexpected provider request.")
        *prior, question = data["input"]
        text, *images = question["content"]
        if (question["role"] != "user" or question["type"] != "message" or text["type"] != "input_text"
                or any(i["type"] != "input_image" or not i["image_url"].startswith("data:image/jpeg;base64,") for i in images)):
            raise ValueError("Incorrect worksheet message format.")
        prompt = text["text"]
        cases = [_fixtures()[_digest(i["image_url"].removeprefix("data:image/jpeg;base64,"))] for i in images]
        if not cases or any(case != cases[0] for case in cases):
            raise ValueError("Missing or mixed page views.")
        case = cases[0]
        if data["instructions"] == PAGE_READER:
            if prior or prompt != ("Read my new page" if self.current else case["query"]):
                raise ValueError("Unexpected content in a page request.")
            self.current = case
            self.exchange.clear()
            self.prompts = ()
            return {"page": case["expected"]}

        if self.current != case or prior != self.exchange or case["expected"] not in data["instructions"]:
            raise ValueError("Stale worksheet or unacknowledged guidance.")
        if not self.prompts:
            if prompt == eval_pages.GUIDED_QUESTION:
                self.prompts = (eval_pages.GUIDED_QUESTION,)
            else:
                profile = next(name for name, files in eval_session.PROFILES.items() if case["file"] in files)
                self.prompts = eval_session.questions_for(case, profile)
        number = len(prior) // 2
        if number >= len(self.prompts) or self.prompts[number] != prompt:
            raise ValueError("Unexpected follow-up or answer key in the request.")
        if number == 0:
            speech = case["firstStep"]
        else:
            speech = "This scripted explanation is for testing the review workflow."
        self.exchange.extend([
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": prompt}]},
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": speech}]},
        ])
        return {"say": speech}


@app.websocket("/simulator")
async def simulate(ws: WebSocket):
    if not local_native(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    lesson = ScriptedLesson()
    try:
        while True:
            request = await ws.receive_json()
            try:
                answer = lesson.reply(request)
            except (KeyError, IndexError, TypeError, AttributeError, ValueError, StopIteration):
                await ws.send_json({"type": "error"})
                return
            # All five price categories. These numbers are independent of the model and page.
            usage = {"total_tokens": 200, "input_tokens": 150, "output_tokens": 50,
                     "input_token_details": {"text_tokens": 100, "image_tokens": 50, "cached_tokens": 22,
                                             "cached_tokens_details": {"text_tokens": 18, "image_tokens": 4}},
                     "output_token_details": {"text_tokens": 50}}
            await ws.send_json({"type": "response.output_text.delta", "delta": json.dumps(answer)})
            await ws.send_json({"type": "response.done", "response": {"status": "completed", "usage": usage}})
    except WebSocketDisconnect:
        return
