"""One OpenAI Realtime connection per glasses lesson, shared by successive turns."""

from dataclasses import dataclass
import json
import os
from urllib.parse import urlencode

from src.ai.telemetry import metrics

from websockets.asyncio.client import connect
from websockets.protocol import State

MODEL = "gpt-realtime-2.1"
REALTIME_BASE = "wss://api.openai.com/v1/realtime"


def configured_model():
    return os.getenv("EDULENS_REALTIME_MODEL") or MODEL


@dataclass(frozen=True)
class LLMMessage:
    role: str
    text: str


class RealtimeLesson:
    def __init__(self, api_key: str, url: str | None = None):
        self.api_key = api_key
        self.model = configured_model()
        self.url = url or REALTIME_BASE + "?" + urlencode({"model": self.model})
        self.connection = None

    async def aclose(self):
        connection, self.connection = self.connection, None
        if connection is not None:
            await connection.close()

    async def stream_lesson(self, question, images, history, system):
        items = [
            {"type": "message", "role": msg.role, "content": [{
                "type": "output_text" if msg.role == "assistant" else "input_text", "text": msg.text,
            }]} for msg in history
        ]
        content = [{"type": "input_text", "text": question}]
        content.extend({"type": "input_image", "image_url": f"data:image/jpeg;base64,{image}"} for image in images)
        items.append({"type": "message", "role": "user", "content": content})
        complete = False
        submitted = False
        usage = None
        try:
            if self.connection is None or self.connection.state != State.OPEN:
                self.connection = await connect(
                    self.url, additional_headers={"Authorization": f"Bearer {self.api_key}"},
                    open_timeout=8, close_timeout=1, max_size=512 * 1024,
                )
            # Only explanations actually heard on the glasses belong in follow-up turns.
            await self.connection.send(json.dumps({"type": "response.create", "response": {
                "conversation": "none", "input": items, "instructions": system,
                "output_modalities": ["text"], "max_output_tokens": 1000,
            }}))
            submitted = True
            async for raw in self.connection:
                event = json.loads(raw)
                if event["type"] == "response.output_text.delta":
                    yield event["delta"]
                elif event["type"] == "response.done":
                    usage = event["response"].get("usage")
                    if event["response"]["status"] != "completed":
                        raise RuntimeError("The tutor could not complete this turn.")
                    complete = True
                    return
                elif event["type"] == "error":
                    raise RuntimeError("The tutor could not process this turn.")
            raise ConnectionError("The tutor connection closed during an explanation.")
        finally:
            if submitted:
                metrics.record_usage(self.model, usage)
            if not complete:
                # A late sentence from an interrupted answer must never reach the next turn.
                await self.aclose()
