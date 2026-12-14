"""Guard what leaves the lesson and what remains in memory while paused."""

import asyncio
import json
import threading

import pytest

from src.api import glasses
from tests.api import test_glasses as lesson

api = lesson.api


@pytest.mark.parametrize("source,picture", lesson.CAMERA_INPUTS, ids=["glasses", "phone"])
@pytest.mark.parametrize("by_camera", [False, True], ids=["spoken", "image"])
def test_pause_discards_existing_camera_buffers_before_end(api, source, picture, by_camera, monkeypatch):
    client, provider = api
    view = glasses.LiveView(source)
    monkeypatch.setattr(glasses, "LiveView", lambda _: view)
    provider.page_reading = '{"page":"assessment"}'
    with client.websocket_connect(lesson.URL) as ws:
        ws.send_json({"type": "start", "lesson": "math", "source": source})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(picture)
        lesson.exchange(ws, 1, "review earlier practice")
        assert view.current()
        if by_camera:
            assert lesson.exchange(ws, 2, "Read this page")[0]["paused"]
        else:
            assert lesson.exchange(ws, 2, "I don't feel safe")[0]["paused"]
        assert not view.current() and not view.samples and view.latest is None
        assert view.decoder is None
        ws.send_bytes(b"ignored")
        assert lesson.exchange(ws, 3, "yes")[0]["paused"]
        ws.send_json({"type": "end"})
    assert len(provider.calls) == int(by_camera)


@pytest.mark.parametrize("source,picture", lesson.CAMERA_INPUTS, ids=["glasses", "phone"])
def test_page_pause_wins_over_an_in_flight_frame(api, source, picture, monkeypatch):
    client, provider = api
    view = glasses.LiveView(source)
    monkeypatch.setattr(glasses, "LiveView", lambda _: view)
    decoding = threading.Event()
    resume = threading.Event()
    completed = threading.Event()
    remember = view.remember

    def delayed_frame(frame):
        decoding.set()
        assert resume.wait(5)
        remember(frame)
        completed.set()

    async def classify(*_):
        provider.waiting.set()
        assert await asyncio.to_thread(decoding.wait, 5)
        yield '{"page":"support"}'

    monkeypatch.setattr(provider, "stream_lesson", classify)
    with client.websocket_connect(lesson.URL) as ws:
        ws.send_json({"type": "start", "lesson": "math", "source": source})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(picture)
        lesson.ask(ws, 1, "Read this page")
        assert provider.waiting.wait(5)
        monkeypatch.setattr(view, "remember", delayed_frame)
        ws.send_bytes(picture)
        try:
            assert ws.receive_json()["paused"]
            assert ws.receive_json()["paused"]
        finally:
            resume.set()
        assert completed.wait(5)
        assert view.latest is None and not view.samples
        assert lesson.exchange(ws, 2, "my turn")[0]["paused"]
        assert not view.samples and view.latest is None and view.decoder is None


@pytest.mark.parametrize("source,picture", lesson.CAMERA_INPUTS, ids=["glasses", "phone"])
@pytest.mark.parametrize("speech,title,lines", [
    ("Tell me where", "Work together", ["you live."]),
    ("What is your", "Next step", ["Look carefully.", "learner key?"]),
    ("Point the camera", "Your turn", ["at your friend."]),
    ("What is your", "Check your work", ["school", "password?"]),
    ("Check the diagram.", "What is your", ["Question 1", "student ID number?"]),
    ("Name?", "What is your", ["Write it here."]),
])
def test_private_speech_and_cue_are_never_delivered_or_remembered(api, source, picture, speech, title, lines, monkeypatch):
    client, provider = api
    received = []

    async def reply(question, images, history, system):
        received.append(history)
        if len(received) == 1:
            for item in [{"say": speech}, {"visual": {"title": title, "lines": lines}}, {"practice": "fractions"}]:
                yield json.dumps(item) + "\n"
        else:
            yield '{"say":"Which fraction is bigger?"}'

    monkeypatch.setattr(provider, "stream_lesson", reply)
    with client.websocket_connect(lesson.URL) as ws:
        ws.send_json({"type": "start", "lesson": "math", "source": source, "visuals": source == "glasses"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(picture)
        lesson.exchange(ws, 1, "use the example")
        lesson.exchange(ws, 2, "yes")
        result = lesson.exchange(ws, 3, "Give me a hint")
        assert result == [{"type": "say", "id": 3, "text": "Let's stay with the worksheet. Which step would you like to try?"},
                          {"type": "done", "id": 3}]
        ws.send_json({"type": "heard", "id": 3})
        assert lesson.exchange(ws, 4, "Try again")[0]["text"] == "Which fraction is bigger?"
        ws.send_json({"type": "end"})
    assert received == [[], []]
