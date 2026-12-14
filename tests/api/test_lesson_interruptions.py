"""Exercise buffered ASGI messages at the boundaries of a lesson turn."""

import asyncio
import base64
import json
from io import BytesIO
from pathlib import Path

import av
import pytest
from PIL import Image
from starlette.websockets import WebSocket

from src.ai.telemetry import Metrics
from src.api import glasses

PICTURE = (Path(__file__).parents[2] / "data/eval/pages/page-01.jpg").read_bytes()


def control(kind, **fields):
    return {"type": "websocket.receive", "text": json.dumps({"type": kind, **fields})}


async def run_lesson(messages, provider, *, close_after=None):
    incoming = asyncio.Queue()
    for message in [{"type": "websocket.connect"}, control("start", lesson="math", source="phone_stand"), *messages]:
        incoming.put_nowait(message)
    packets = []

    async def send(message):
        if message["type"] == "websocket.send":
            packet = json.loads(message["text"])
            packets.append(packet)
            if packet.get("type") == "done" and packet["id"] == close_after:
                incoming.put_nowait(control("end"))

    ws = WebSocket({"type": "websocket", "client": ("127.0.0.1", 12345), "headers": []}, incoming.get, send)
    async with asyncio.timeout(3):
        await glasses.live_lesson(ws, tutor=provider)
    return packets


class PageReader:
    def __init__(self):
        self.questions = []
        self.images = []

    async def stream_lesson(self, question, images, history, system):
        self.questions.append(question)
        self.images.append(images)
        yield '{"page":"1/2=2/4"}'


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["cancel", "replace", "pause", "end", "disconnect"])
async def test_interruption_as_first_frame_arrives(monkeypatch, stop):
    provider = PageReader()
    metrics = Metrics()
    monkeypatch.setattr(glasses, "metrics", metrics)
    # Decoding the first image runs in a worker. The turn waits for that image
    # on the event loop. Its interruption is already queued behind the image.
    messages = [control("ask", id=1, text="Read the first page"), {"type": "websocket.receive", "bytes": PICTURE}]
    if stop == "cancel":
        messages.append(control("cancel"))
    if stop in {"cancel", "replace"}:
        messages.append(control("ask", id=2, text="Please try reading that again"))
    elif stop == "pause":
        messages.append(control("ask", id=2, text="This is a quiz"))
    elif stop == "end":
        messages.append(control("end"))
    else:
        messages.append({"type": "websocket.disconnect", "code": 1000})
    packets = await run_lesson(messages, provider, close_after=2)
    assert provider.questions == (["Please try reading that again"] if stop in {"cancel", "replace"} else [])
    assert all(packet.get("id") != 1 for packet in packets)
    if stop == "pause":
        assert all(packet["paused"] for packet in packets if packet.get("id") == 2)
    assert metrics.snapshot()["operations"]["page"]["outcomes"]["cancelled"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("text", "operation"), [("Read my work", "page"), ("use the example", "local")])
async def test_buffered_cancel_before_turn_starts_is_counted_once(monkeypatch, text, operation):
    metrics = Metrics()
    monkeypatch.setattr(glasses, "metrics", metrics)
    packets = await run_lesson([control("ask", id=1, text=text), control("cancel"), control("end")], PageReader())
    assert packets == [{"type": "ready"}]
    snapshot = metrics.snapshot()
    assert snapshot["turns"] == 1
    assert snapshot["operations"][operation]["outcomes"]["cancelled"] == 1


def frame_message(size):
    buffer = BytesIO()
    Image.new("RGB", size).save(buffer, format="JPEG")
    return {"type": "websocket.receive", "bytes": buffer.getvalue()}


@pytest.mark.asyncio
@pytest.mark.parametrize(("replacement", "new_sheet"), [
    ("Could you read my new page?", True), ("Read the next worksheet", True),
    ("Scan a different page", True), ("Look at another worksheet", True), ("Switch to this worksheet", True),
    ("Read this page please", False), ("Can you see it now?", False),
])
async def test_replacing_pending_page_read_selects_the_requested_image(replacement, new_sheet):
    provider = PageReader()
    messages = [control("ask", id=1, text="Read my work"), frame_message((96, 96)),
                control("ask", id=2, text=replacement)]
    if new_sheet:
        messages.append(frame_message((40, 50)))
    packets = await run_lesson(messages, provider, close_after=2)
    assert all(packet.get("id") != 1 for packet in packets)
    assert provider.questions == [replacement] and len(provider.images[0]) == 1
    with Image.open(BytesIO(base64.b64decode(provider.images[0][0]))) as image:
        assert image.size == ((40, 50) if new_sheet else (96, 96))


def test_switch_discards_hevc_picture_buffered_before_request():
    stream = (Path(__file__).parent / "fixtures/lesson.hevc").read_bytes()
    packets = [bytes(packet) for packet in av.CodecContext.create("hevc", "r").parse(stream)]
    view = glasses.LiveView()
    view.ingest(packets[0] + packets[1])
    assert view.current()
    view.new_worksheet()
    view.ingest(packets[2])  # Releases the second pre-switch picture from the HEVC parser.
    assert view.current() == []
    view.ingest(packets[3])  # The first post-switch interframe can use the same decoder.
    assert len(view.current()) == 1
