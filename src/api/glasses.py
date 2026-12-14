"""Decode wearable video in memory and send selected page views for each coaching turn."""

import asyncio
import base64
import json
import os
import threading
import time
from collections import deque
from contextlib import aclosing, suppress
from io import BytesIO
from typing import Annotated

import av
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import Field, TypeAdapter
from websockets.exceptions import WebSocketException

from src.ai.attempts import PriorAttempt
from src.ai.fraction_lesson import FractionLesson, read_fraction_page
from src.ai.guidance import Conversation, RejectedOutput, guidance_prompt, read_guidance
from src.ai.realtime_lesson import RealtimeLesson
from src.ai.safety.content_safety import lesson_pause
from src.ai.telemetry import metrics
from src.api.access import local_native

router = APIRouter(prefix="/api/v1/glasses", tags=["Tutoring"])
HISTORY = TypeAdapter(Annotated[list[PriorAttempt], Field(max_length=24)])
MAX_CHUNK = 512 * 1024
MAX_PIXELS = 1920 * 1080
FRAME_LIFETIME = 4.0
FIRST_VIEW_WAIT = 2.0
PROVIDER_TIMEOUT = 40
GUIDANCE_FALLBACK = "Let's stay with the worksheet. Which step would you like to try?"

class LiveView:
    def __init__(self, source="glasses"):
        self.source = source
        self._frame_lock = threading.Lock()
        self.paused = False
        self.decoder = None
        if source == "glasses":
            self.decoder = av.CodecContext.create("hevc", "r")
            self.decoder.thread_count = 1
            self.decoder.copy_opaque = True
            self.decoder.options = {"max_pixels": str(MAX_PIXELS)}
        self.samples = deque(maxlen=3)
        self.latest = None
        self.updated = 0.0
        self.unparsed = 0
        self.received_bytes = self.packet_offset = self.worksheet_offset = 0

    def ingest(self, data: bytes):
        if self.paused:
            return
        if not 0 < len(data) <= MAX_CHUNK:
            raise ValueError("Invalid video chunk")
        if self.source == "phone_stand":
            try:
                with Image.open(BytesIO(data), formats=["JPEG"]) as image:
                    if image.width * image.height > MAX_PIXELS:
                        raise ValueError("Frame too large")
                    self.remember(ImageOps.exif_transpose(image).convert("RGB"))
            except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
                raise ValueError("Invalid camera image") from error
            return
        decoder = self.decoder
        if decoder is None:
            return
        self.received_bytes += len(data)
        self.unparsed += len(data)
        for packet in decoder.parse(data):
            if self.paused:
                return
            self.unparsed = 0
            # Annex B packets can span chunks. Keep their start offsets through decoder reordering.
            packet.opaque = self.packet_offset
            self.packet_offset += packet.size
            for frame in decoder.decode(packet):
                if frame.width * frame.height > MAX_PIXELS:
                    raise ValueError("Frame too large")
                if frame.opaque is not None and frame.opaque >= self.worksheet_offset:
                    self.remember(frame)
        if self.unparsed > 2 * MAX_CHUNK:
            raise ValueError("Invalid camera stream")

    def remember(self, frame):
        # A page classification can pause the lesson while a worker is decoding.
        # Serialize only publication and clearing, never the decode itself.
        with self._frame_lock:
            if self.paused:
                return
            self.latest = frame
            self.updated = time.monotonic()
            if not self.samples or self.updated - self.samples[-1][0] >= 1:
                self.samples.append((self.updated, frame))

    def new_worksheet(self):
        self.samples.clear()
        self.latest = None
        self.worksheet_offset = self.received_bytes

    def pause(self):
        # Pauses last until disconnect. Release decoded pictures and partial HEVC
        # packets now, even if the client leaves the connection open.
        with self._frame_lock:
            self.paused = True
            self.new_worksheet()
            self.decoder = None
            self.unparsed = 0

    def current(self):
        now = time.monotonic()
        if self.latest is None or now - self.updated > FRAME_LIFETIME:
            return []
        recent = [f for t, f in self.samples if now - t <= FRAME_LIFETIME and self.updated - t >= 0.5]
        return [*recent[-2:], self.latest]


def encode_page(frame):
    page = frame.copy() if isinstance(frame, Image.Image) else frame.to_image()
    page.thumbnail((1280, 1280))
    out = BytesIO()
    page.save(out, "JPEG", quality=85)
    return base64.b64encode(out.getvalue()).decode("ascii")


def fraction_events(turn, reply, visuals):
    for index, sentence in enumerate(reply["speech"]):
        event = {"type": "say", "id": turn, "text": sentence}
        if reply.get("paused"):
            event["paused"] = True
        if index == 0 and reply["check"] is not None:
            # Playback can be interrupted immediately. Deliver the local score before speech starts.
            event.update(check=reply["check"], practice=reply["practice"])
        yield event
        if index == 0 and visuals and reply["visual"]:
            yield {"type": "visual", "id": turn, "title": "One half equals two quarters",
                   "equivalentBars": True, "lines": ["1/2 = 2/4"]}
    done = {"type": "done", "id": turn}
    if reply.get("paused"):
        done["paused"] = True
    if reply["guided"]:
        done["guided"] = True
    if reply["practice"]:
        done["practice"] = reply["practice"]
    if reply["check"] is not None:
        done["check"] = reply["check"]
    yield done


async def send_events(ws, events):
    for event in events:
        await ws.send_json(event)


class LessonTurn:
    """Own one accepted turn's frame request, delivery task and recorded outcome."""

    def __init__(self, operation, started, view):
        self.operation = operation
        self.started = started
        self.view = view
        self.frame_request = None
        self.task = None
        self.in_provider = False

    def request_view(self):
        self.frame_request = asyncio.get_running_loop().create_future()
        self.offer_view()

    def offer_view(self):
        if self.frame_request is not None and not self.frame_request.done():
            frames = self.view.current()
            if frames:
                self.frame_request.set_result(frames)

    async def frames(self):
        try:
            async with asyncio.timeout(FIRST_VIEW_WAIT):
                return await self.frame_request
        except TimeoutError:
            return []
        finally:
            self.frame_request = None

    def finish(self, outcome):
        if self.started is not None:
            metrics.record_turn((time.perf_counter() - self.started) * 1000, self.operation, outcome)
            self.started = None

    async def provider_result(self, response, deadline):
        try:
            self.in_provider = True
            return await response
        finally:
            self.in_provider = False
            # A provider may catch cancellation and return its buffered reply or a transport error.
            if self.started is None:
                raise asyncio.CancelledError
            if deadline.expired():
                raise TimeoutError

    async def stop(self):
        # A buffered interrupt can arrive before the delivery coroutine runs its first line.
        self.finish("cancelled")
        if self.task is not None:
            self.task.cancel()
            # A transport may take time to close. Only a provider task can be
            # left draining, since provider_result discards its late reply.
            if not self.in_provider:
                with suppress(asyncio.CancelledError):
                    await self.task
        self.frame_request = None


class LessonSession:
    """Per-connection context. Model requests share one transport, local actions do not."""

    def __init__(self, tutor, lesson, visuals):
        self.tutor = tutor
        self.lesson = lesson
        self.visuals = visuals
        self.provider = asyncio.Lock()
        self.conversation = Conversation()


async def teach(ws, session, turn, question, active, local_events):
    llm, lesson, visuals = session.tutor, session.lesson, session.visuals
    conversation = session.conversation
    outcome = "success"

    try:
        if lesson is not None:
            if local_events is not None:
                await send_events(ws, local_events)
                return
            if llm is None:
                outcome = "unavailable"
                message = ("Page reading is unavailable. Say “use the example” to try built-in math practice."
                           if lesson.phase == "page" else
                           "Live questions are unavailable. Say “explain again” to replay the example, or “my turn” to practise.")
                await send_events(ws, fraction_events(turn, lesson.reply(message), visuals))
                return
        # Select pictures after acquiring the shared transport. Waiting behind
        # an interrupted request must not turn old pictures into a fresh view.
        async with asyncio.timeout(PROVIDER_TIMEOUT) as deadline, session.provider:
            active.request_view()
            frames = await active.frames()
            if not frames:
                outcome = "timeout"
                await ws.send_json({"type": "notice", "id": turn, "text": "I don't have a current view yet. Look at the material and ask again."})
                return
            images = await asyncio.to_thread(lambda: [encode_page(frame) for frame in frames])
            if lesson is not None and lesson.phase == "page":
                reading = await active.provider_result(read_fraction_page(llm, question, images), deadline)
                if reading == "unclear":
                    outcome = "invalid"
                response = lesson.page_reply(reading)
                conversation.clear()
                if response.get("paused"):
                    active.view.pause()
                    del frames, images
                await send_events(ws, fraction_events(turn, response, visuals))
                return
            prompt = guidance_prompt(lesson, visuals)
            events, narration, practice = await active.provider_result(
                read_guidance(llm, question, images, conversation.snapshot(), prompt, visuals), deadline)
        for event in events:
            await ws.send_json(dict(event, id=turn))
        done = {"type": "done", "id": turn}
        # A successful math hint is guided work even if the tutor omitted a
        # topic. Readbacks, withheld output and independent turns exit elsewhere.
        if lesson is not None:
            done["guided"] = True
        if practice and (lesson is None or practice in ("equivalent_fractions", "algebraic_fractions", "ratios", "equations")):
            done["practice"] = practice
        # Sending can yield after the device receives the packet. Its acknowledgement
        # can arrive before send_json returns, including for a text-only reply.
        conversation.offer(turn, question, narration)
        try:
            await ws.send_json(done)
        except BaseException:
            conversation.interrupt()
            raise
    except asyncio.CancelledError:
        outcome = "cancelled"
        raise
    except WebSocketDisconnect:
        outcome = "cancelled"
    except RejectedOutput:
        outcome = "rejected"
        with suppress(WebSocketDisconnect, RuntimeError):
            await ws.send_json({"type": "say", "id": turn, "text": GUIDANCE_FALLBACK})
            await ws.send_json({"type": "done", "id": turn})
    except Exception as error:  # noqa: BLE001
        # Keep provider details and student content off the wire and out of telemetry.
        if isinstance(error, TimeoutError):
            outcome = "timeout"
        elif isinstance(error, (ValueError, KeyError, TypeError)):
            outcome = "invalid"
        elif isinstance(error, (WebSocketException, RuntimeError, OSError)):
            outcome = "provider_error"
        else:
            outcome = "internal_error"
        with suppress(WebSocketDisconnect, RuntimeError):
            await ws.send_json({"type": "notice", "id": turn, "text": "I couldn't finish that explanation. Please ask again."})
    finally:
        active.finish(outcome)


async def lesson_tutor():
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        yield None
        return
    async with aclosing(RealtimeLesson(key)) as tutor:
        yield tutor


@router.websocket("/live")
async def live_lesson(ws: WebSocket, tutor: Annotated[RealtimeLesson | None, Depends(lesson_tutor)]):
    if not local_native(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    # Join interrupted provider cleanup before releasing this connection's tutor.
    async with asyncio.TaskGroup() as deliveries:
        await serve(ws, tutor, deliveries)


async def serve(ws, tutor, deliveries):
    session = None
    active = None
    close_code = None
    last_turn = 0
    try:
        async with asyncio.timeout(10):
            opening = await ws.receive()
        raw = opening.get("text") or ""
        config = json.loads(raw) if len(raw) <= 8192 else None
        if not isinstance(config, dict) or config.get("type") != "start":
            raise ValueError("Missing start")
        source = config.get("source", "glasses")
        if source not in ("glasses", "phone_stand"):
            raise ValueError("Invalid camera source")
        view = LiveView(source)
        visuals = config.get("visuals") is True
        previous = HISTORY.validate_python(config.get("lastAttempts", []))
        # An older recorder can only save the original score fields.
        version = config.get("scoreVersion")
        guard = FractionLesson(
            [p.model_dump() for p in previous], config.get("stage"), config.get("goal"),
            score_version=2 if type(version) is int and version == 2 else 1,
        )
        lesson = guard if config.get("lesson") in ("fractions", "math") else None
        if tutor is None and lesson is None:
            await ws.send_json({"type": "error", "text": "The glasses tutor is unavailable. Configure the OpenAI key on the lesson server."})
            await ws.close(code=1013)
            return
        session = LessonSession(tutor, lesson, visuals)
        conversation = session.conversation
        ready = {"type": "ready"}
        if source == "phone_stand" and config.get("reportTutorMode") is True:
            ready["tutorMode"] = "built_in_only" if tutor is None else "live_configured"
            if config.get("reportEarlierPractice") is True and lesson is not None and lesson.plan is not None:
                ready["earlierPractice"] = True
        await ws.send_json(ready)
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                # Old clients may keep sending camera data after tutoring is paused.
                if view.paused:
                    continue
                await asyncio.to_thread(view.ingest, message["bytes"])
                if active is not None:
                    active.offer_view()
                continue
            raw = message.get("text") or ""
            if len(raw) > 4096:
                raise ValueError("Control too large")
            event = json.loads(raw)
            if not isinstance(event, dict):
                raise TypeError("Invalid control")
            kind = event.get("type")
            if kind == "end":
                close_code = 1000
                break
            if kind == "heard":
                conversation.acknowledge(event.get("id"))
                continue
            if kind not in ("ask", "cancel"):
                raise ValueError("Unknown control")
            if active is not None:
                await active.stop()
                active = None
            conversation.interrupt()
            if kind == "ask":
                turn, question = event.get("id"), event.get("text")
                if (type(turn) is not int or turn <= last_turn or not isinstance(question, str)
                        or not 0 < len(question.strip()) <= 1000):
                    raise ValueError("Invalid question")
                started = time.perf_counter()
                last_turn = turn
                previous_problem = guard.problem_version
                reply = lesson.turn(question) if lesson else guard.pause(lesson_pause(question))
                operation = "local" if reply is not None else "page" if lesson and lesson.phase == "page" else "guided"
                active = LessonTurn(operation, started, view)
                if guard.phase in {"support", "assessment"}:
                    view.pause()
                    conversation.clear()
                    await send_events(ws, fraction_events(turn, reply, False))
                    active.finish("success")
                    continue
                if previous_problem != guard.problem_version:
                    conversation.clear()
                    if guard.phase == "page":
                        view.new_worksheet()
                local_events = fraction_events(turn, reply, visuals) if reply is not None else None
                if reply is not None and reply["check"] is not None:
                    # Commit the score on the wire before reading a buffered cancel, ask, or end.
                    # The remaining narration and completion can still be interrupted.
                    await ws.send_json(next(local_events))
                active.task = deliveries.create_task(teach(ws, session, turn, question.strip(), active, local_events))
    except WebSocketDisconnect:
        pass
    except (ValueError, TypeError, RuntimeError, TimeoutError, av.FFmpegError):
        close_code = 1003
    finally:
        if active is not None:
            await active.stop()
        if session is not None:
            session.conversation.clear()
        if close_code is not None:
            with suppress(RuntimeError, WebSocketDisconnect):
                await ws.close(code=close_code)
