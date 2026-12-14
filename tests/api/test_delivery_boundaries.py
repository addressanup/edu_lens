"""Keep local lesson controls responsive while a canceled provider request releases its connection."""

import asyncio
import json
from contextlib import asynccontextmanager

import pytest
from starlette.websockets import WebSocket

from src.api import glasses
from tests.api.test_glasses import VIDEO, Provider
from tests.api.test_lesson_interruptions import PICTURE, control


class ClosingProvider:
    def __init__(self):
        self.reading = asyncio.Event()
        self.closing = asyncio.Event()
        self.release = asyncio.Event()
        self.questions = []
        self.overlap = False

    async def stream_lesson(self, question, images, history, system):
        self.questions.append(question)
        if len(self.questions) == 1:
            self.reading.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                self.closing.set()
                await self.release.wait()
            yield '{"page":"1/2=2/4"}'
        else:
            self.overlap = not self.release.is_set()
            yield '{"page":"3/5=?/20"}'


@asynccontextmanager
async def reading(source, frame):
    provider = ClosingProvider()
    incoming, outgoing = asyncio.Queue(), asyncio.Queue()
    for message in ({"type": "websocket.connect"}, control("start", lesson="math", source=source),
                    {"type": "websocket.receive", "bytes": frame}, control("ask", id=1, text="Read my worksheet")):
        incoming.put_nowait(message)

    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            incoming.task_done()  # The route finished processing the previous client message.
        message = await incoming.get()
        delivered = True
        return message

    async def send(message):
        if message["type"] == "websocket.send":
            outgoing.put_nowait(json.loads(message["text"]))

    ws = WebSocket({"type": "websocket", "client": ("127.0.0.1", 12345), "headers": []}, receive, send)
    route = asyncio.create_task(glasses.live_lesson(ws, tutor=provider))
    try:
        async with asyncio.timeout(3):
            assert await outgoing.get() == {"type": "ready"}
            await provider.reading.wait()
            yield incoming, outgoing, provider
    finally:
        provider.release.set()
        incoming.put_nowait(control("end"))
        await asyncio.wait_for(route, 3)
    assert outgoing.empty()


@pytest.mark.asyncio
@pytest.mark.parametrize(("source", "frame"), [("phone_stand", PICTURE), ("glasses", VIDEO)],
                         ids=["phone-replacement", "glasses-cancel-then-ask"])
@pytest.mark.parametrize(("question", "word"), [("I am being bullied at school", "trusted adult"),
                                               ("This is a quiz", "assessment")])
async def test_local_pause_reaches_the_device_while_a_canceled_page_read_is_still_closing(source, frame, question, word):
    async with reading(source, frame) as (incoming, outgoing, provider):
        if source == "glasses":
            incoming.put_nowait(control("cancel"))
        incoming.put_nowait(control("ask", id=2, text=question))
        await provider.closing.wait()
        for turn in (2, 3):
            if turn == 3:
                incoming.put_nowait(control("heard", id=1))
                incoming.put_nowait(control("ask", id=3, text="my turn"))
            reply = await outgoing.get()
            assert reply["id"] == turn and reply["type"] == "say" and reply["paused"]
            assert word in reply["text"] and "check" not in reply
            assert await outgoing.get() == {"type": "done", "id": turn, "paused": True}
    assert provider.questions == ["Read my worksheet"]


@pytest.mark.asyncio
@pytest.mark.parametrize("supersede", [False, True], ids=["finish-next-read", "replace-queued-read"])
async def test_only_the_latest_waiting_read_can_acquire_the_provider_connection(supersede):
    async with reading("phone_stand", PICTURE) as (incoming, outgoing, provider):
        incoming.put_nowait(control("ask", id=2, text="Try reading it again"))
        await provider.closing.wait()
        if supersede:
            incoming.put_nowait(control("ask", id=3, text="Read this new page"))
        incoming.put_nowait({"type": "websocket.receive", "bytes": PICTURE})
        await incoming.join()
        assert provider.questions == ["Read my worksheet"]
        provider.release.set()

        turn = 3 if supersede else 2
        reply = await outgoing.get()
        assert reply["id"] == turn and reply["type"] == "say" and "3/5=?/20" in reply["text"]
        assert await outgoing.get() == {"type": "done", "id": turn}
    assert provider.questions == ["Read my worksheet", "Read this new page" if supersede else "Try reading it again"]
    assert not provider.overlap


@pytest.mark.asyncio
@pytest.mark.parametrize("delivered", [True, False], ids=["displayed-before-send-returned", "send-failed"])
async def test_followup_context_matches_the_completion_that_reached_the_phone(delivered):
    provider = Provider()
    incoming = asyncio.Queue()
    following = asyncio.Event()
    for message in ({"type": "websocket.connect"}, control("start", source="phone_stand"),
                    {"type": "websocket.receive", "bytes": PICTURE}, control("ask", id=1, text="Why is this equal?")):
        incoming.put_nowait(message)

    async def send(message):
        if message["type"] != "websocket.send":
            return
        packet = json.loads(message["text"])
        if packet["type"] == "done" and packet["id"] == 1:
            if not delivered:
                raise RuntimeError("Completion could not be sent")
            # The device received completion and displayed the first answer. The server's
            # send is still suspended while the transport drains its buffers.
            incoming.put_nowait(control("heard", id=1))
            incoming.put_nowait(control("ask", id=2, text="Which groups did you mean?"))
            await following.wait()
        elif packet["type"] == "notice" and packet["id"] == 1:
            incoming.put_nowait(control("heard", id=1))
            incoming.put_nowait(control("ask", id=2, text="Which groups did you mean?"))
        elif packet["type"] == "done" and packet["id"] == 2:
            following.set()
            incoming.put_nowait(control("end"))

    ws = WebSocket({"type": "websocket", "client": ("127.0.0.1", 12345), "headers": []}, incoming.get, send)
    await asyncio.wait_for(glasses.live_lesson(ws, tutor=provider), 3)
    display_history = [
        ("user", "Why is this equal?"), ("assistant", "Compare the two groups. Which parts match?"),
    ]
    assert [(entry.role, entry.text) for entry in provider.calls[1][2]] == (display_history if delivered else [])
