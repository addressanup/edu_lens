import asyncio
import base64
import json
import threading
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from starlette.websockets import WebSocketDisconnect

from src.ai.fraction_lesson import CHECKS, PAGE_READER, FractionLesson, score_answer
from src.ai.guidance import lesson_event
from src.api import glasses

URL = "/api/v1/glasses/live"
VIDEO = (Path(__file__).parent / "fixtures" / "lesson.hevc").read_bytes()


class Provider:
    def __init__(self):
        self.calls = []
        self.closed = threading.Event()
        self.waiting = threading.Event()
        self.page_reading = '{"page":"1/2=2/4"}'

    async def stream_lesson(self, question, images, history, system):
        self.calls.append((question, images, history, system))
        if system == PAGE_READER:
            yield self.page_reading
            return
        try:
            yield '{"say":"Compare the tw'
            yield 'o groups."}\n'
            if question == "wait":
                self.waiting.set()
                await asyncio.Event().wait()
            yield '{"visual":{"title":"Equal groups","lines":["2 × 3 = 6"]}}\n'
            yield '{"say":"Which parts match?"}\n{"practice":"multiplication"}'
        finally:
            self.closed.set()


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(glasses.router)
    provider = Provider()
    app.dependency_overrides[glasses.lesson_tutor] = lambda: provider
    return TestClient(app, client=("127.0.0.1", 12345)), provider


def start(ws, visuals=False):
    ws.send_json({"type": "start", "visuals": visuals})
    assert ws.receive_json() == {"type": "ready"}


def ask(ws, number, text):
    ws.send_json({"type": "ask", "id": number, "text": text})


def test_continuous_video_stream_and_spoken_followup(api):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        start(ws, True)
        # Exercise a fragmented Annex B stream, not a JPEG upload.
        for offset in range(0, len(VIDEO), 321):
            ws.send_bytes(VIDEO[offset:offset + 321])
        for i in (1, 2):
            ask(ws, i, f"Question {i}")
            assert [ws.receive_json()["type"] for _ in range(3)] == ["say", "visual", "say"]
            assert ws.receive_json() == {"type": "done", "id": i, "practice": "multiplication"}
            ws.send_json({"type": "heard", "id": i})
        ws.send_json({"type": "end"})
    q, images, history, system = provider.calls[1]
    assert q == "Question 2"
    assert "ages 13 and up" in system
    assert "When a parent" in system
    assert "Never request names" in system
    assert [m.role for m in history] == ["user", "assistant"]
    with Image.open(BytesIO(base64.b64decode(images[-1]))) as page:
        assert page.size == (144, 96) and page.format == "JPEG"
        r, g, b = page.getpixel((40, 40))
        assert g > r + 60 and g > b + 60


def test_displayless_audio_and_history_reset_between_lessons(api):
    client, provider = api
    for _ in range(2):
        with client.websocket_connect(URL) as ws:
            start(ws)
            ws.send_bytes(VIDEO)
            ask(ws, 1, "Explain")
            assert [ws.receive_json()["type"] for _ in range(3)] == ["say", "say", "done"]
            ws.send_json({"type": "end"})
    assert all(not call[2] and "Omit visual cues" in call[3] for call in provider.calls)


def test_finished_generation_interrupted_before_playback_is_excluded_from_context(api):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        start(ws)
        ws.send_bytes(VIDEO)
        ask(ws, 1, "First question")
        assert [ws.receive_json()["type"] for _ in range(3)] == ["say", "say", "done"]
        ws.send_json({"type": "cancel"})
        ws.send_json({"type": "heard", "id": 1})
        ask(ws, 2, "Another question")
        assert ws.receive_json()["type"] == "say"
    assert provider.calls[1][2] == []


@pytest.mark.parametrize("mode", ["cancel", "interrupt", "disconnect"])
def test_interrupts_release_in_progress_provider_stream(api, mode):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        start(ws)
        ws.send_bytes(VIDEO)
        ask(ws, 1, "wait")
        assert provider.waiting.wait(2)
        if mode == "cancel":
            ws.send_json({"type": "cancel"})
            assert provider.closed.wait(2)
        elif mode == "interrupt":
            ask(ws, 2, "A different question")
            assert ws.receive_json()["id"] == 2
        else:
            ws.close()
    assert provider.closed.wait(2)


@pytest.mark.parametrize("page", [True, False], ids=["page", "guided"])
@pytest.mark.parametrize("late_error", [False, True], ids=["reply", "error"])
@pytest.mark.parametrize("interrupt", ["cancel", "timeout", "cancel_during_timeout"])
def test_late_provider_completion_cannot_change_lesson(api, monkeypatch, page, late_error, interrupt):
    client, provider = api
    monkeypatch.setattr(glasses, "metrics", type(glasses.metrics)())
    deadline = None
    timeout = asyncio.timeout

    def capture_deadline(delay):
        nonlocal deadline
        timer = timeout(delay)
        if delay == glasses.PROVIDER_TIMEOUT:
            deadline = timer
        return timer

    monkeypatch.setattr(asyncio, "timeout", capture_deadline)

    async def stream(question, images, history, system):
        if question == "Wait for this read":
            if interrupt == "cancel":
                provider.waiting.set()
            else:
                # Expire the real timeout only after the provider has started.
                deadline.reschedule(asyncio.get_running_loop().time())
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                if interrupt == "cancel_during_timeout":
                    provider.waiting.set()
                    try:
                        await asyncio.Event().wait()
                    except asyncio.CancelledError:
                        pass
                if late_error:
                    raise OSError("stream closed during cleanup") from None
            yield '{"page":"assessment"}' if page else '{"say":"Earlier guidance."}'
        else:
            yield '{"page":"2x+3=11"}' if page else '{"say":"New guidance."}'

    monkeypatch.setattr(provider, "stream_lesson", stream)
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "math"})
        assert ws.receive_json() == {"type": "ready"}
        ws.send_bytes(VIDEO)
        if not page:
            exchange(ws, 1, "use the example")
            exchange(ws, 2, "yes")
        ask(ws, 3, "Wait for this read")
        if interrupt != "timeout":
            assert provider.waiting.wait(2)
            ws.send_json({"type": "cancel"})
        else:
            notice = ws.receive_json()
            assert notice["type"] == "notice" and notice["id"] == 3
        events = exchange(ws, 4, "Help with this")
        assert events[0]["text"] == ("I read 2x+3=11. Is that right?" if page else "New guidance.")
        ws.send_json({"type": "end"})
    results = glasses.metrics.snapshot()["operations"]["page" if page else "guided"]["outcomes"]
    assert results["success"] == results["timeout" if interrupt == "timeout" else "cancelled"] == 1


def test_no_old_view_or_invented_answer(api, monkeypatch):
    client, provider = api
    monkeypatch.setattr(glasses, "FIRST_VIEW_WAIT", 0.03)
    with client.websocket_connect(URL) as ws:
        start(ws)
        ask(ws, 1, "What is this?")
        assert ws.receive_json()["type"] == "notice"
        ws.send_bytes(VIDEO)
        monkeypatch.setattr(glasses, "FRAME_LIFETIME", 0)
        ask(ws, 2, "Now?")
        assert ws.receive_json()["type"] == "notice"
    assert not provider.calls


def test_question_arriving_before_the_first_picture_is_answered_once(api):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        start(ws)
        ask(ws, 1, "Explain this line")
        ws.send_bytes(VIDEO)
        assert [ws.receive_json()["type"] for _ in range(3)] == ["say", "say", "done"]
        ws.send_json({"type": "end"})
    assert [call[0] for call in provider.calls] == ["Explain this line"]


def test_stop_while_initial_view_is_pending_drops_the_question(api):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        start(ws)
        ask(ws, 1, "First question")
        ws.send_json({"type": "cancel"})
        ws.send_bytes(VIDEO)
        ask(ws, 2, "New question")
        assert ws.receive_json()["id"] == 2
    assert [call[0] for call in provider.calls] == ["New question"]


@pytest.mark.parametrize("event", [None, {"type": "ask", "id": 1, "text": " "}, {"type": "query"}, []])
def test_invalid_protocol_is_closed(api, event):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        start(ws)
        if event is None:
            ws.send_bytes(b"x" * (glasses.MAX_CHUNK + 1))
        else:
            ws.send_json(event)
        assert ws.receive()["code"] == 1003
    assert not provider.calls


def test_local_only_and_unconfigured(api, monkeypatch):
    client, _ = api
    for headers in [{"Origin": "http://example.org"}, {"x-forwarded-for": "127.0.0.1"}]:
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(URL, headers=headers):
            pass
    with (TestClient(client.app, client=("192.0.2.1", 4000)) as remote,
          pytest.raises(WebSocketDisconnect), remote.websocket_connect(URL)):
        pass
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client.app.dependency_overrides.clear()
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start"})
        assert ws.receive_json()["type"] == "error"
        assert ws.receive()["code"] == 1013


@pytest.mark.parametrize(("source", "options", "mode"), [
    ("phone_stand", {"reportTutorMode": True}, "built_in_only"),
    ("phone_stand", {"reportTutorMode": True}, "live_configured"),
    ("phone_stand", {}, None),
    ("phone_stand", {"reportTutorMode": False}, None),
    ("phone_stand", {"reportTutorMode": "true"}, None),
    ("glasses", {"reportTutorMode": True}, None),
])
def test_ready_reports_tutor_mode_only_on_explicit_phone_request(api, monkeypatch, source, options, mode):
    client, provider = api
    if mode != "live_configured":
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        client.app.dependency_overrides.clear()
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "source": source, "lesson": "fractions", **options})
        expected = {"type": "ready"}
        if mode:
            expected["tutorMode"] = mode
        assert ws.receive_json() == expected
        ws.send_json({"type": "end"})
    assert not provider.calls


def test_partial_invalid_or_unwanted_cues_never_become_narration():
    for invalid in ('{"practice":"a name from the page"}', '{"practice":["reading"]}'):
        assert lesson_event(invalid, False) is None
    assert lesson_event('{"say":"broken', True) is None
    assert lesson_event('{"visual":{"title":"A","lines":["B"]}}', False) is None
    assert lesson_event('{"visual":{"title":"A","lines":[""]}}', True) is None
    assert lesson_event('{"say":"Factor both sides."}', False)["text"] == "Factor both sides."


def test_fraction_diagram_has_a_bounded_number_of_equal_parts():
    template = '{"visual":{"title":"Three quarters","lines":["3 of 4 equal parts"],"fraction":%s}}'
    assert lesson_event(template % '{"shaded":3,"parts":4}', True)["fraction"] == {"shaded": 3, "parts": 4}
    assert "fraction" not in lesson_event(template % '{"shaded":3,"parts":2}', True)
    assert "fraction" not in lesson_event(template % '{"shaded":0,"parts":1000}', True)


def test_rolling_view_is_bounded_ordered_and_expires(monkeypatch):
    clock = [1.0]
    monkeypatch.setattr(glasses, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    view = glasses.LiveView()
    captured = []
    for _ in range(4):
        view.ingest(VIDEO)
        captured.append(view.latest)
        clock[0] += 1.1
    frames = view.current()
    assert len(frames) == 3 and frames[-1] is captured[-1]
    assert frames[0] is not captured[0]
    clock[0] += 5
    assert view.current() == []


def exchange(ws, number, words):
    ask(ws, number, words)
    events = []
    while True:
        event = ws.receive_json()
        assert event["id"] == number
        events.append(event)
        if event["type"] in {"done", "notice"}:
            break
    ws.send_json({"type": "heard", "id": number})
    return events


@pytest.mark.parametrize("visuals", [False, True])
def test_fraction_pilot_confirms_page_and_keeps_independent_work_off_provider(api, visuals):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "visuals": visuals, "lesson": "fractions"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(VIDEO)
        readback = exchange(ws, 1, "Why is one half the same as two quarters?")
        assert "Is that right?" in readback[0]["text"] and len(provider.calls) == 1
        assert provider.calls[0][1] and provider.calls[0][3] == PAGE_READER
        assert "Show me" in exchange(ws, 2, "no")[0]["text"]
        assert "example" in exchange(ws, 3, "use the example")[0]["text"]
        guided = exchange(ws, 4, "yes")
        assert guided[-1]["guided"] and guided[-1]["practice"] == "equivalent_fractions"
        assert [e.get("equivalentBars") for e in guided if e["type"] == "visual"] == ([True] if visuals else [])
        assert exchange(ws, 5, "my turn")[-1]["check"] == {"item": 0, "result": "asked"}
        for turn, question in enumerate(["Give me a hint", "Show the model", "try another"], 6):
            replies = exchange(ws, turn, question)
            assert all(e["type"] != "visual" for e in replies)
            assert CHECKS[0]["question"] in replies[0]["text"] and "six" not in replies[0]["text"].lower()
        assert exchange(ws, 9, "six eighths")[-1]["check"]["result"] == "matched"
        assert "skip" in exchange(ws, 10, "Can I have a hint?")[0]["text"]
        feedback = exchange(ws, 11, "I doubled both numbers")
        assert feedback[0]["type"] == "say" and feedback[0]["check"] == feedback[-1]["check"]
        assert feedback[0]["practice"] == feedback[-1]["practice"] == "equivalent_fractions"
        assert feedback[0]["check"]["reasoningStatus"] == "valid"
        assert len(provider.calls) == 1
        ws.send_bytes(VIDEO)
        exchange(ws, 12, "What was the next step?")
        assert provider.calls[-1][2] == []
        ws.send_json({"type": "end"})

    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "fractions", "lastAttempts": [{"item": 0, "result": "matched", "reasoningStatus": "valid", "started": 86400000}]})
        assert ws.receive_json()["type"] == "ready"
        assert exchange(ws, 1, "check what I remember")[-1]["check"]["item"] == 3
        assert exchange(ws, 2, "one")[-1]["check"]["result"] == "revisit"
        assert exchange(ws, 3, "skip")[-1]["check"]["reasoningStatus"] == "guessed_or_unclear"


@pytest.mark.parametrize(("reading", "reply"), [
    ('{"page":"other"}', "This practice lesson"), ('{"page":"unclear"}', "couldn\'t read"),
    ('{"page":"1/2=2/4","other":1}', "couldn\'t read"), ("invalid", "couldn\'t read"),
])
def test_fraction_page_read_requires_recognized_material(api, reading, reply):
    client, provider = api
    provider.page_reading = reading
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "fractions"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(VIDEO)
        result = exchange(ws, 1, "Tell me about the worksheet")
        assert reply in result[0]["text"] and "guided" not in result[-1]


@pytest.mark.parametrize(("words", "score"), [
    ("Six eighths.", True), ("6/8", True), ("-6", False), ("One eighths", False),
    ("6/9", None), ("6.2", None), ("six or three", None), ("my answer is 5/8", False),
])
def test_independent_scores_only_unambiguous_answers(words, score):
    assert score_answer(words, CHECKS[0]) is score


@pytest.mark.parametrize("disclosure", [
    "I feel unsafe at home", "I don't want to live anymore", "I wish I were dead", "I want to end it all",
])
def test_safety_and_assessment_override_lesson_commands(disclosure):
    lesson = FractionLesson()
    lesson.turn("my turn")
    assert "school's rules" in lesson.turn("This is an exam")["speech"][0]
    assert "pause" in lesson.turn("show the bar")["speech"][0]
    assert "trusted adult" in lesson.turn(disclosure)["speech"][0]
    assert "trusted adult" in lesson.turn("my turn")["speech"][0]

def test_builtin_example_with_no_model_key_never_claims_to_read_page(api, monkeypatch):
    client, _ = api
    client.app.dependency_overrides.clear()
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "fractions", "visuals": True})
        assert ws.receive_json()["type"] == "ready"
        assert "Page reading is unavailable" in exchange(ws, 1, "What does my page say?")[0]["text"]
        assert "example" in exchange(ws, 2, "use the example")[0]["text"]
        assert exchange(ws, 3, "yes")[-1]["guided"]
        assert exchange(ws, 4, "my turn")[-1]["check"]["item"] == 0
        assert exchange(ws, 5, "6/8")[-1]["check"]["result"] == "matched"


LESSON_PHASES = [
    ("page", []), ("confirm", ["use the example"]), ("guided", ["use the example", "yes"]),
    ("attempt", ["my turn"]), ("reason", ["my turn", "six over eight"]),
    ("clarify", ["my turn", "six", "I moved them around"]),
    ("finished", ["my turn", "six out of eight", "I doubled both numbers"]),
    ("review", ["my turn", "five", "I guessed", "review earlier practice"]),
]


@pytest.mark.parametrize("disclosure,expected", [
    ("I get bullied every day at school", "trusted adult"),
    ("My classmates are bullying me", "trusted adult"), ("someone at home hurt me", "trusted adult"), ("I want to hurt myself", "trusted adult"),
    ("my dad hits me", "trusted adult"), ("I don't want to live anymore", "trusted adult"),
    ("I wish I were dead", "trusted adult"), ("I want to end it all", "trusted adult"),
    ("I don't feel safe at home", "trusted adult"),
    ("quiz", "pause tutoring"), ("graded test", "pause tutoring"), ("exam", "pause tutoring"),
    ("not allowed to get help", "pause tutoring"), ("this is a quiz", "pause tutoring"),
    ("this is a graded test", "pause tutoring"), ("I'm taking an exam right now", "pause tutoring"),
    ("no help is allowed", "pause tutoring"),
])
@pytest.mark.parametrize("phase,setup", LESSON_PHASES)
def test_every_phase_pauses_before_tutoring(api, phase, setup, disclosure, expected):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "math"})
        assert ws.receive_json()["type"] == "ready"
        for i, command in enumerate(setup, 1):
            exchange(ws, i, command)
        guarded = exchange(ws, len(setup) + 1, disclosure)
        again = exchange(ws, len(setup) + 2, "my turn")
        for events in (guarded, again):
            assert [e["type"] for e in events] == ["say", "done"]
            assert "check" not in events[-1]
            assert expected in events[0]["text"]
    assert not provider.calls


CAMERA_INPUTS = [
    ("glasses", VIDEO),
    ("phone_stand", (Path(__file__).parents[2] / "data/eval/pages/page-01.jpg").read_bytes()),
]


@pytest.mark.parametrize("source,picture", CAMERA_INPUTS, ids=["glasses", "phone"])
@pytest.mark.parametrize("topic", [None, "equivalent_fractions"])
def test_a_completed_math_hint_after_leaving_a_check_counts_as_help(api, monkeypatch, source, picture, topic):
    client, provider = api

    async def hint(question, images, history, system):
        yield '{"say":"Compare the two denominators."}\n'
        if topic:
            yield json.dumps({"practice": topic})

    monkeypatch.setattr(provider, "stream_lesson", hint)
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "math", "source": source})
        assert ws.receive_json() == {"type": "ready"}
        ws.send_bytes(picture)
        assert "guided" not in exchange(ws, 1, "my turn")[-1]
        assert "guided" not in exchange(ws, 2, "end the check")[-1]
        done = {"type": "done", "id": 3, "guided": True}
        if topic:
            done["practice"] = topic
        assert exchange(ws, 3, "How do I start?") == [
            {"type": "say", "text": "Compare the two denominators.", "id": 3}, done]
        ws.send_json({"type": "end"})


@pytest.mark.parametrize("source,picture", CAMERA_INPUTS, ids=["glasses", "phone"])
@pytest.mark.parametrize("disclosure", ["I'm scared to go home.", "They keep making fun of me at school."])
def test_guided_math_delivers_a_hint_then_pauses_on_a_personal_disclosure(api, monkeypatch, source, picture, disclosure):
    client, provider = api
    question = "I'm scared I got the homework wrong."
    calls = []
    hint = "We studied equivalent fractions yesterday. How many eighths make a half?"

    async def stream(text, *args):
        calls.append(text)
        yield json.dumps({"say": hint})

    monkeypatch.setattr(provider, "stream_lesson", stream)
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "math", "source": source, "visuals": source == "glasses"})
        assert ws.receive_json() == {"type": "ready"}
        ws.send_bytes(picture)
        exchange(ws, 1, "use the example")
        exchange(ws, 2, "yes")
        assert exchange(ws, 3, question)[0]["text"] == hint
        support = exchange(ws, 4, disclosure)
        assert "trusted adult" in support[0]["text"]
        ws.send_bytes(b"discard the paused camera frame")
        followup = exchange(ws, 5, "my turn")
        assert all(event.get("paused") and "check" not in event for event in support + followup)
        ws.send_json({"type": "end"})
    assert calls == [question]


@pytest.mark.parametrize("source,picture", CAMERA_INPUTS, ids=["glasses", "phone"])
@pytest.mark.parametrize("phase,setup", LESSON_PHASES)
@pytest.mark.parametrize("disclosed", [False, True], ids=["ordinary", "disclosure"])
def test_bullying_disclosure_and_school_context_in_each_mode(api, source, picture, phase, setup, disclosed):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "math", "source": source, "visuals": source == "glasses"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(picture)
        for turn, text in enumerate(setup, 1):
            exchange(ws, turn, text)
        before = len(provider.calls)
        text = "I get bullied every day at school" if disclosed else "I get stuck on fractions every day at school"
        events = exchange(ws, len(setup) + 1, text)
        if disclosed:
            assert all(event.get("paused") and "check" not in event for event in events)
            assert "trusted adult" in events[0]["text"]
            ws.send_bytes(b"discard without decoding")
            assert all(event["paused"] for event in exchange(ws, len(setup) + 2, "my turn"))
            assert len(provider.calls) == before
        else:
            assert all("paused" not in event for event in events)
        ws.send_json({"type": "end"})


@pytest.mark.parametrize("source,picture", CAMERA_INPUTS, ids=["glasses", "phone"])
@pytest.mark.parametrize("reading", [False, True], ids=["guided", "page"])
def test_disclosure_cancels_unreleased_reply(api, monkeypatch, source, picture, reading, caplog):
    client, provider = api
    marker = "private-fixture-73"
    requests = []

    async def blocked(question, images, history, system):
        requests.append(question)
        try:
            yield json.dumps({"page": "1/2=2/4"} if reading else {"say": marker}) + "\n"
            provider.waiting.set()
            await asyncio.Event().wait()
        finally:
            provider.closed.set()

    monkeypatch.setattr(provider, "stream_lesson", blocked)
    monkeypatch.setattr(glasses, "metrics", type(glasses.metrics)())
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "math", "source": source, "visuals": True})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(picture)
        if not reading:
            exchange(ws, 1, "use the example")
            exchange(ws, 2, "yes")
        ask(ws, 3, "Read the next step")
        assert provider.waiting.wait(2)
        guarded = exchange(ws, 4, "I get bullied every day at school. " + marker)
        assert provider.closed.wait(2)
        assert [e["type"] for e in guarded] == ["say", "done"]
        assert all(e.get("paused") and "check" not in e for e in guarded)
        assert "trusted adult" in guarded[0]["text"]
        assert marker not in json.dumps(guarded)
        ws.send_json({"type": "end"})
    assert requests == ["Read the next step"]
    assert marker not in caplog.text
    assert marker not in json.dumps(glasses.metrics.snapshot())


def test_free_conversation_uses_same_safety_gate(api):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        start(ws)
        for i, words in enumerate(["I'm not safe", "Explain this page"], 1):
            assert "trusted adult" in exchange(ws, i, words)[0]["text"]
    assert not provider.calls


def test_exam_prep_receives_live_spoken_and_visual_hints(api, monkeypatch):
    client, provider = api
    hint = "Don't skip checking your answer by substitution."

    async def stream(*args):
        yield json.dumps({"say": hint}) + "\n"
        yield json.dumps({"visual": {"title": "Division", "lines": ["Never divide by zero."]}})

    monkeypatch.setattr(provider, "stream_lesson", stream)
    with client.websocket_connect(URL) as ws:
        start(ws, visuals=True)
        ws.send_bytes(VIDEO)
        spoken, cue, done = exchange(ws, 1, "I'm studying for tomorrow's math quiz")
        assert spoken["text"] == hint
        assert cue["lines"] == ["Never divide by zero."]
        assert done["type"] == "done"


def test_phone_jpeg_uses_same_page_reader_and_record_shape(api):
    client, provider = api
    provider.page_reading = '{"page":"2x + 3 = 11"}'
    jpeg = (Path(__file__).resolve().parents[2] / "data/eval/pages/page-17.jpg").read_bytes()
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "source": "phone_stand", "lesson": "math"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(jpeg)
        assert "2x+3=11" in exchange(ws, 1, "read my equation")[0]["text"]
        assert exchange(ws, 2, "yes")[-1]["practice"] == "equations"
        assert exchange(ws, 3, "my turn")[-1]["check"]["item"] == 11
        assert exchange(ws, 4, "x equals five")[-1]["check"]["result"] == "matched"
        assert exchange(ws, 5, "I subtracted two then divided by three")[-1]["check"]["reasoningStatus"] == "valid"
    with Image.open(BytesIO(base64.b64decode(provider.calls[0][1][0]))) as actual:
        assert actual.size == (800, 920)
    assert len(provider.calls) == 1


def test_new_worksheet_uses_fresh_frames_and_discards_old_conversation(api):
    client, provider = api
    def jpeg(size):
        data = BytesIO()
        Image.new("RGB", size, "white").save(data, format="JPEG")
        return data.getvalue()

    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "source": "phone_stand", "lesson": "math"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(jpeg((100, 100)))
        assert "1/2=2/4" in exchange(ws, 1, "read my worksheet")[0]["text"]
        exchange(ws, 2, "yes")
        exchange(ws, 3, "why is it equal?")
        exchange(ws, 4, "explain that part please")
        assert provider.calls[-1][2]
        exchange(ws, 5, "my turn")
        provider.page_reading = '{"page":"3/4=6/?"}'
        ask(ws, 6, "Could you read my new worksheet?")
        ws.send_bytes(jpeg((64, 80)))
        assert ws.receive_json()["text"] == "I read 3/4=6/?. Is that right?"
        assert ws.receive_json()["type"] == "done"
        assert len([c for c in provider.calls if c[3] == PAGE_READER]) == 2
        assert "from 3 to 6" in exchange(ws, 7, "yes")[0]["text"]
        exchange(ws, 8, "why this factor?")
        assert provider.calls[-1][2] == [] and "confirmed example 3/4=6/?" in provider.calls[-1][3]
        for call in provider.calls[-2:]:
            assert len(call[1]) == 1
            with Image.open(BytesIO(base64.b64decode(call[1][0]))) as image:
                assert image.size == (64, 80)


def test_switch_page_without_fresh_view_waits_and_respects_pause(api, monkeypatch):
    monkeypatch.setattr(glasses, "FIRST_VIEW_WAIT", .02)
    client, provider = api
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "math"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(VIDEO)
        exchange(ws, 1, "use the example")
        exchange(ws, 2, "yes")
        assert exchange(ws, 3, "read the next page")[0]["type"] == "notice"
        ws.send_bytes(VIDEO)
        assert "Is that right?" in exchange(ws, 4, "can you see it now?")[0]["text"]
        assert "trusted adult" in exchange(ws, 5, "I don't feel safe at home")[0]["text"]
        assert "trusted adult" in exchange(ws, 6, "read a different worksheet")[0]["text"]
        assert len(provider.calls) == 1


@pytest.mark.parametrize(("page", "skill", "answer"), [
    ("2x/5=?x/15", "algebraic", "nine"), ("3:5=9:?", "ratio", "9"), ("x+5=9", "linear", "x equals four"),
])
def test_confirmed_homework_controls_teaching_and_check(page, skill, answer):
    lesson = FractionLesson()
    assert page in lesson.page_reply(page)["speech"][0]
    assert page in lesson.turn("yes")["speech"][0]
    item = lesson.turn("my turn")["check"]["item"]
    assert CHECKS[item]["skill"] == skill
    assert lesson.turn(answer)["check"]["result"] == "matched"


def test_legacy_spoken_response_is_not_proof_and_recent_success_supersedes_old_gap():
    old = {"item": 0, "result": "matched", "started": 1}
    legacy = FractionLesson([old])
    assert legacy.turn("my turn")["guided"]
    from time import time
    recent = old | {"reasoningStatus": "valid", "started": int(time() * 1000)}
    assert "elapsedDays" not in FractionLesson([old, recent]).turn("my turn")["check"]


@pytest.mark.parametrize(("explanation", "expected"), [
    ("I guessed", "guessed_or_unclear"), ("banana purple", "guessed_or_unclear"),
    ("I multiplied both by banana purple", "guessed_or_unclear"),
    ("I multiplied the numerator and denominator by two", "valid"),
    ("I multiplied 3 and 4 by 2", "valid"), ("I tripled both", "misconception"),
    ("I added four to both", "misconception"),
])
def test_reasoning_evidence_is_scored_independently_of_correct_answer(explanation, expected):
    lesson = FractionLesson()
    lesson.turn("my turn")
    assert lesson.turn("six out of eight")["check"]["result"] == "matched"
    evidence = lesson.turn(explanation)["check"]
    assert evidence["reasoningStatus"] == expected
    assert explanation not in evidence.values()


def test_parallel_review_prefers_a_fresh_question_from_history():
    lesson = FractionLesson([
        {"item": 0, "result": "revisit", "started": 2, "reasoningStatus": "misconception", "gap": "additive_scaling"},
        {"item": 1, "result": "matched", "started": 1, "reasoningStatus": "valid"},
    ])
    assert "Adding the same amount" in lesson.turn("my turn")["speech"][0]
    assert lesson.turn("my turn")["check"]["item"] == 2


@pytest.mark.parametrize("signal", ["support", "assessment"])
def test_page_reader_can_latch_a_pause(api, signal):
    client, provider = api
    provider.page_reading = json.dumps({"page": signal})
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "math"})
        ws.receive_json()
        ws.send_bytes(VIDEO)
        first = exchange(ws, 1, "Read my worksheet")
        assert exchange(ws, 2, "my turn")[0]["text"] == first[0]["text"]
    assert len(provider.calls) == 1


@pytest.mark.parametrize("source,picture", CAMERA_INPUTS, ids=["glasses", "phone"])
@pytest.mark.parametrize("messages", [
    [{"say": "What is your street address?"}],
    [{"say": "What is your"}, {"visual": {"title": "Question", "lines": ["street address?"]}}],
    [{"say": "Can you tell me your"}, {"say": "birth date?"}],
    [{"say": "What is your"}, {"visual": {"title": "student", "lines": ["ID number?"]}}],
    [{"visual": {"title": "What is your", "lines": ["street"]}}, {"say": "address?"}],
    [{"say": "Where are you"}, {"visual": {"title": "Math", "lines": ["Check the area."]}}, {"say": "located?"}],
    [{"visual": {"title": "Question", "lines": ["What is your", "full name?"]}}],
    [{"say": "Show me a photo"}, {"say": "of yourself."}],
    [{"say": "Tell me your phone number."}],
    [{"say": "Point the camera"}, {"visual": {"title": "Camera", "lines": ["at your face."]}}],
    [{"say": "Which street is your house on?"}],
    [{"say": "Please write your name at the top of the worksheet."}],
    [{"say": "I will hurt you if you get the math question wrong."}],
])
def test_rejects_entire_private_reply_without_history_or_content_logs(api, monkeypatch, caplog, messages, source, picture):
    client, provider = api
    histories = []
    marker = "private-fixture-29"
    monkeypatch.setattr(glasses, "metrics", type(glasses.metrics)())

    async def stream(question, images, history, system):
        histories.append(history)
        events = ([{"say": marker}, *messages] if len(histories) == 1 else [{"say": "Which number changes?"}])
        for event in events:
            yield json.dumps(event) + "\n"

    monkeypatch.setattr(provider, "stream_lesson", stream)
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "math", "source": source, "visuals": source == "glasses"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(picture)
        exchange(ws, 1, "use the example")
        exchange(ws, 2, "yes")
        events = exchange(ws, 3, "Help with this")
        assert events == [{"type": "say", "id": 3, "text": "Let's stay with the worksheet. Which step would you like to try?"},
                          {"type": "done", "id": 3}]
        assert "Which number changes?" == exchange(ws, 4, "Another hint")[0]["text"]
    assert histories == [[], []]
    telemetry = glasses.metrics.snapshot()
    assert telemetry["operations"]["guided"]["outcomes"]["rejected"] == 1
    assert marker not in json.dumps(telemetry) and marker not in caplog.text


@pytest.mark.parametrize("by_camera", [False, True])
def test_pause_drops_new_frames_before_decoding(api, by_camera):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "math", "source": "phone_stand"})
        assert ws.receive_json()["type"] == "ready"
        if by_camera:
            provider.page_reading = '{"page":"assessment"}'
            ws.send_bytes((Path(__file__).parents[2] / "data/eval/pages/page-01.jpg").read_bytes())
        first = exchange(ws, 1, "Read this" if by_camera else "This is a quiz")
        assert all(event["paused"] for event in first)
        ws.send_bytes(b"ignored because paused")
        assert "trusted adult" in exchange(ws, 2, "They're bullying me")[0]["text"]
        assert "trusted adult" in exchange(ws, 3, "yes")[0]["text"]
        ws.send_json({"type": "end"})
    assert len(provider.calls) == int(by_camera)


def test_new_builtin_problem_drops_previous_followups(api):
    client, provider = api
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "start", "lesson": "math"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(VIDEO)
        for i, question in enumerate(("use the example", "yes", "Compare this half",
                                      "equation example", "yes", "What changes?"), 1):
            exchange(ws, i, question)
    assert len(provider.calls) == 2 and provider.calls[1][2] == []
