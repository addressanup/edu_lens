"""
EduLens API Server

FastAPI backend for EduLens smart glasses tutoring system.
Provides endpoints for:
- Tutoring queries (text and image)
- Health checks
- Session management
"""

import asyncio
import base64
import io
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from copy import copy
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode
from typing import List, Optional

from dotenv import load_dotenv

load_dotenv()


from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

# Database imports
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.api.models import (
    Base,
    ChildCreate,
    ChildDB,
    ChildResponse,
    ChildUpdate,
    create_async_db_engine,
)
from src.api.session_broadcaster import ParentWebSocketHandler, SessionBroadcaster

# WebSocket handler import
from src.api.websocket_handler import FrameMessage, GlassesWebSocketHandler

from src.ai.tutor_inference import TutorProviderError
from src.ai.realtime_lesson import MODEL as GLASSES_MODEL

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Session storage (in production, use Redis)
sessions: dict = {}
tutor_engine = None

# Active observation handlers (WebSocket connections)
observation_handlers: dict[str, GlassesWebSocketHandler] = {}

# Active session broadcasters for parent monitoring
session_broadcasters: dict[str, SessionBroadcaster] = {}

# Database session factory (initialized at startup)
async_session_factory = None


class TutorQuery(BaseModel):
    """Request model for tutoring queries."""

    query: str = Field(..., min_length=1, max_length=2000, description="The student's question")
    session_id: Optional[str] = Field(None, description="Session ID for conversation continuity")
    student_age: Optional[int] = Field(8, ge=6, le=18, description="Student's age in years")
    student_grade: Optional[str] = Field(None, max_length=48, description="Student's grade level, if supplied")
    subject: Optional[str] = Field(
        None, description="Subject area (math, reading, science, social_studies)"
    )


class TutorResponse(BaseModel):
    """Response model for tutoring queries."""

    response: str
    response_type: str
    session_id: str
    hints_remaining: Optional[int] = None
    subject_detected: Optional[str] = None


class HealthResponse(BaseModel):
    """Health check response."""

    status: str
    version: str
    llm_provider: str
    vision_available: bool
    glasses_model: str
    glasses_key_configured: bool
    uptime_seconds: float


# Track server start time
start_time = time.time()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize and cleanup resources."""
    global tutor_engine, async_session_factory

    logger.info("Starting EduLens API server...")

    engine = None
    async_session_factory = None
    # Initialize database
    try:
        database_url = os.getenv("DATABASE_URL")
        if database_url:
            engine = create_async_db_engine()
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async_session_factory = async_sessionmaker(
                engine, class_=AsyncSession, expire_on_commit=False
            )
            logger.info("Database initialized successfully")
        else:
            logger.warning("Database-backed profiles are unavailable without DATABASE_URL")
    except Exception as e:
        logger.warning(f"Database-backed profiles are unavailable: {e}")
        async_session_factory = None

    from src.ai.llm_service import LLMProvider, LLMService
    from src.ai.tutor_inference import TutorEngine

    try:
        service = LLMService.from_env(os.getenv("LLM_PROVIDER", "deepseek"))
        if service.config.provider != LLMProvider.OLLAMA and not service.config.api_key:
            raise ValueError("No API key configured for the selected provider")
        tutor_engine = TutorEngine(llm_service=service, offline_fallback=False)
    except Exception as exc:
        logger.warning("Tutor unavailable: %s", exc)
        tutor_engine = None

    app.state.tutor = tutor_engine
    try:
        yield
    finally:
        app.state.tutor = None
        sessions.clear()
        tutor_engine = None
        async_session_factory = None
        if engine is not None:
            await engine.dispose()


# Create FastAPI app
app = FastAPI(
    title="EduLens API",
    description="Tutoring, learner profiles, and live homework sessions for EduLens.",
    version="1.0.0",
    lifespan=lifespan,
    swagger_ui_oauth2_redirect_url=None,
    swagger_ui_parameters={"docExpansion": "none"},
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, restrict to specific origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Live tutoring WebSocket router (student app camera streaming)
from src.api.glasses import router as glasses_router
from src.api.learning_records import router as learning_records_router
from src.api.live_ws import router as live_ws_router  # noqa: E402

app.include_router(live_ws_router)
app.include_router(glasses_router)
app.include_router(learning_records_router)


def get_or_create_session(session_id: Optional[str]) -> str:
    """Get existing session or create new one."""
    if session_id and session_id in sessions:
        return session_id

    # Use provided session_id or generate new one
    new_id = session_id if session_id else str(uuid.uuid4())
    sessions[new_id] = {
        "created_at": time.time(),
        "history": [],
        "context": {},
        "lock": asyncio.Lock(),
    }
    return new_id


async def generate_session_reply(session_id: str, query: str, context: dict):
    session = sessions[session_id]
    async with session["lock"]:
        if "tutor" not in session:
            # Share the model and curriculum. Each session owns its conversation state.
            session["tutor"] = copy(tutor_engine)
            session["tutor"].reset_conversation()
        result = await asyncio.to_thread(session["tutor"].generate_response, query, context)
        session["history"].append(
            {"query": query, "response": result["response"], "timestamp": time.time()}
        )
        return result


@app.get("/health", response_model=HealthResponse, tags=["Service"])
async def health_check():
    """Health check endpoint."""
    glasses_key = bool(os.getenv("OPENAI_API_KEY"))
    return HealthResponse(
        status="healthy" if tutor_engine or glasses_key else "degraded",
        version="1.0.0",
        llm_provider=os.getenv("LLM_PROVIDER", "deepseek"),
        vision_available=bool(tutor_engine and tutor_engine.llm_service.supports_vision),
        glasses_model=GLASSES_MODEL,
        glasses_key_configured=glasses_key,
        uptime_seconds=time.time() - start_time,
    )


@app.get("/", tags=["Service"])
async def root(request: Request):
    """Open the tutor in a browser and return the service index for API clients."""
    if "text/html" in request.headers.get("accept", ""):
        return RedirectResponse("/demo", headers={"Vary": "Accept"})
    return JSONResponse(
        {
            "service": "EduLens API",
            "version": "1.0.0",
            "docs": "/docs",
            "health": "/health",
            "demo": "/demo",
        },
        headers={"Vary": "Accept"},
    )


@app.get("/demo", tags=["Service"])
async def serve_demo():
    """Serve the web demo interface."""
    return FileResponse(
        Path(__file__).resolve().parents[2] / "web" / "index.html", media_type="text/html"
    )


@app.post("/api/v1/tutor/query", response_model=TutorResponse, tags=["Tutoring"])
async def tutor_query(request: TutorQuery):
    """
    Process a tutoring query.

    Send a question and receive a Socratic teaching response.
    """
    if not tutor_engine:
        raise HTTPException(status_code=503, detail="Tutor engine not available")

    session_id = get_or_create_session(request.session_id)

    # Build context
    context = {
        "age": request.student_age or 8,
        "grade": request.student_grade,
        "subject": request.subject or "general",
    }

    # Add session context if exists
    if session_id in sessions:
        session_ctx = sessions[session_id].get("context", {})
        if "problem_statement" in session_ctx:
            context["problem_statement"] = session_ctx["problem_statement"]

    try:
        result = await generate_session_reply(session_id, request.query, context)

        return TutorResponse(
            response=result["response"],
            response_type=result["response_type"],
            session_id=session_id,
            hints_remaining=result.get("hints_remaining"),
            subject_detected=context["subject"],
        )

    except TutorProviderError as exc:
        raise HTTPException(503, "The tutor could not provide a reply. Please try again.") from exc


@app.post("/api/v1/tutor/image", tags=["Tutoring"])
async def tutor_image(
    image: UploadFile = File(..., description="Homework image to analyze"),
    session_id: Optional[str] = Form(None),
    student_age: int = Form(8, ge=6, le=18),
    student_grade: Optional[str] = Form(None, max_length=48),
    question: Optional[str] = Form(None),
):
    """
    Process a homework image.

    Upload an image of homework to extract text and get tutoring help.
    """
    if not tutor_engine:
        raise HTTPException(status_code=503, detail="Tutor engine not available")

    try:
        # Read image
        contents = await image.read()

        def read_text():
            try:
                import cv2
                import numpy as np
                from src.vision.ocr_engine import OCREngine
            except ImportError:
                import pytesseract
                from PIL import Image, UnidentifiedImageError

                try:
                    with Image.open(io.BytesIO(contents)) as uploaded:
                        return pytesseract.image_to_string(uploaded)
                except UnidentifiedImageError as exc:
                    raise HTTPException(422, "Upload a readable image") from exc
                except pytesseract.TesseractNotFoundError as exc:
                    raise HTTPException(503, "OCR is unavailable on this server") from exc

            img = (
                cv2.imdecode(np.frombuffer(contents, np.uint8), cv2.IMREAD_COLOR)
                if contents
                else None
            )
            if img is None:
                raise HTTPException(422, "Upload a readable image")
            return OCREngine().extract_structured_content(img).full_text

        extracted_text = await asyncio.to_thread(read_text)

        # Store extracted text in session
        session_id = get_or_create_session(session_id)
        sessions[session_id]["context"]["problem_statement"] = extracted_text[:1000]

        # Build context
        context = {
            "age": student_age,
            "grade": student_grade,
            "subject": "general",
            "problem_statement": (
                extracted_text[:1000] if extracted_text else "Image uploaded but text not detected"
            ),
        }

        # Generate response
        query = (
            question
            if question
            else f"I see this problem: {extracted_text[:500]}. Can you help me understand it?"
        )
        result = await generate_session_reply(session_id, query, context)

        return {
            "session_id": session_id,
            "extracted_text": extracted_text[:500] if extracted_text else None,
            "response": result["response"],
            "response_type": result["response_type"],
        }

    except TutorProviderError as exc:
        raise HTTPException(503, "The tutor could not provide a reply. Please try again.") from exc
    except ImportError as exc:
        raise HTTPException(503, "OCR is unavailable on this server") from exc


@app.post("/api/v1/tutor/vision", tags=["Tutoring"])
async def tutor_vision(
    image: UploadFile = File(..., description="Homework photo for the vision model"),
    question: Optional[str] = Form(None),
    session_id: Optional[str] = Form(None),
    child_name: str = Form("friend"),
    child_age: int = Form(8),
):
    """
    Send the homework photo to the configured vision model. The model sees the page and answers with a
    Socratic, age-appropriate hint.

    This is the one-shot counterpart of the /ws/live streaming protocol.
    """
    if not tutor_engine:
        raise HTTPException(status_code=503, detail="Tutor engine not available")

    try:
        contents = await image.read()
        image_b64 = base64.b64encode(contents).decode("utf-8")

        from src.api.live_tutor import TUTOR_SYSTEM_PROMPT

        llm = tutor_engine.llm_service
        prompt = (
            f"The child ({child_name}, age {child_age}) "
            + (f'asks: "{question}"' if question else "needs help with what is shown.")
            + "\n\nLook at the attached image of their work and respond "
            "following your tutoring guidelines."
        )

        response = await llm.generate_with_image(
            prompt=prompt,
            image_base64=image_b64,
            image_mime=image.content_type or "image/jpeg",
            system=TUTOR_SYSTEM_PROMPT,
            detail="original",
            max_tokens=1000,  # thinking model: reasoning tokens count against this
            temperature=0.6,
        )

        return {
            "session_id": get_or_create_session(session_id),
            "response": response.content.strip(),
            "model": response.model,
            "usage": response.usage,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.warning("Vision tutoring failed: %s", e)
        raise HTTPException(503, "Vision tutoring is unavailable with the current provider") from e


@app.get("/api/v1/session/{session_id}", tags=["Tutoring"])
async def get_session(session_id: str):
    """Get session history."""
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = sessions[session_id]
    return {
        "session_id": session_id,
        "created_at": session["created_at"],
        "history_count": len(session["history"]),
        "history": session["history"][-10:],  # Last 10 interactions
    }


@app.delete("/api/v1/session/{session_id}", tags=["Tutoring"])
async def delete_session(session_id: str):
    """Delete a session (COPPA compliance - data deletion)."""
    if session_id in sessions:
        del sessions[session_id]
        return {"status": "deleted", "session_id": session_id}
    raise HTTPException(status_code=404, detail="Session not found")


@app.get("/api/v1/subjects", tags=["Tutoring"])
async def list_subjects():
    """List available tutoring subjects."""
    return {
        "subjects": [
            {"id": "math", "name": "Mathematics", "grades": ["K-6"]},
            {"id": "reading", "name": "Reading & Language Arts", "grades": ["K-6"]},
            {"id": "science", "name": "Science", "grades": ["K-6"]},
            {"id": "social_studies", "name": "Social Studies", "grades": ["K-6"]},
        ]
    }


# ============================================
# Database Dependency
# ============================================


async def get_db():
    """Get database session."""
    if async_session_factory is None:
        raise HTTPException(status_code=503, detail="Database not available")
    async with async_session_factory() as session:
        yield session


# ============================================
# Child Profile API Endpoints
# ============================================


@app.post("/api/v1/children", response_model=ChildResponse, tags=["Profiles"])
async def create_child(child: ChildCreate, db: AsyncSession = Depends(get_db)):
    """
    Create a new child profile.

    Parent app uses this to set up a child with age, grade, and language.
    """
    db_child = ChildDB(**child.model_dump())
    db.add(db_child)
    await db.commit()
    await db.refresh(db_child)

    logger.info(f"Created child profile: {db_child.id}")
    return ChildResponse.model_validate(db_child)


@app.get("/api/v1/children", response_model=List[ChildResponse], tags=["Profiles"])
async def list_children(parent_id: Optional[str] = None, db: AsyncSession = Depends(get_db)):
    """
    List all children profiles.

    Optionally filter by parent_id.
    """
    query = select(ChildDB)
    if parent_id:
        query = query.where(ChildDB.parent_id == parent_id)

    result = await db.execute(query)
    children = result.scalars().all()

    return [ChildResponse.model_validate(c) for c in children]


@app.get("/api/v1/children/{child_id}", response_model=ChildResponse, tags=["Profiles"])
async def get_child(child_id: str, db: AsyncSession = Depends(get_db)):
    """Get a specific child profile by ID."""
    result = await db.execute(select(ChildDB).where(ChildDB.id == child_id))
    child = result.scalar_one_or_none()

    if not child:
        raise HTTPException(status_code=404, detail="Child not found")

    return ChildResponse.model_validate(child)


@app.put("/api/v1/children/{child_id}", response_model=ChildResponse, tags=["Profiles"])
async def update_child(child_id: str, updates: ChildUpdate, db: AsyncSession = Depends(get_db)):
    """Update a child profile."""
    result = await db.execute(select(ChildDB).where(ChildDB.id == child_id))
    child = result.scalar_one_or_none()

    if not child:
        raise HTTPException(status_code=404, detail="Child not found")

    # Apply updates
    update_data = updates.model_dump(exclude_unset=True)
    if any(value is None for value in update_data.values()):
        raise HTTPException(422, "Profile fields cannot be null")
    for field, value in update_data.items():
        setattr(child, field, value)

    await db.commit()
    await db.refresh(child)

    logger.info(f"Updated child profile: {child_id}")
    return ChildResponse.model_validate(child)


@app.delete("/api/v1/children/{child_id}", tags=["Profiles"])
async def delete_child(child_id: str, db: AsyncSession = Depends(get_db)):
    """
    Delete a child profile (COPPA compliance - right to deletion).

    This also deletes all associated sessions.
    """
    result = await db.execute(select(ChildDB).where(ChildDB.id == child_id))
    child = result.scalar_one_or_none()

    if not child:
        raise HTTPException(status_code=404, detail="Child not found")

    await db.delete(child)
    await db.commit()

    logger.info(f"Deleted child profile: {child_id}")
    return {"status": "deleted", "child_id": child_id}


# ============================================
# Voice API Endpoints
# ============================================


class VoiceQueryRequest(BaseModel):
    """Request model for voice-based tutoring query."""

    transcript: str = Field(..., min_length=1, description="Transcribed speech text")
    child_id: Optional[str] = None
    session_id: Optional[str] = None
    language: str = "en"


class VoiceQueryResponse(BaseModel):
    """Response model for voice query."""

    response: str
    response_type: str
    session_id: str
    audio_url: Optional[str] = None


class TranscriptionResponse(BaseModel):
    """Response model for audio transcription."""

    transcript: str
    confidence: float
    language: str


@app.post("/api/v1/voice/transcribe", response_model=TranscriptionResponse, tags=["Voice"])
async def transcribe_audio(
    audio: UploadFile = File(..., description="Audio file (WAV, MP3, M4A)"),
    language: str = Form("en"),
):
    """
    Transcribe audio to text.

    Upload audio from smart glasses and get text transcription.
    Uses Whisper ASR for high-quality child speech recognition.
    """
    try:
        from src.audio.speech_recognizer import SpeechConfig, SpeechRecognizer
    except ImportError as exc:
        raise HTTPException(503, "Speech recognition is unavailable on this server") from exc

    recognizer = SpeechRecognizer(SpeechConfig(language=None if language == "auto" else language))
    with NamedTemporaryFile() as recording:
        while chunk := await audio.read(1024 * 1024):
            recording.write(chunk)
        recording.flush()
        result = await recognizer.transcribe(recording.name)
    return TranscriptionResponse(
        transcript=result.text, confidence=result.confidence, language=result.language
    )


@app.post("/api/v1/voice/query", response_model=VoiceQueryResponse, tags=["Voice"])
async def voice_query(request: VoiceQueryRequest):
    """
    Process a voice-based tutoring query.

    Takes transcribed text and returns AI response with optional TTS audio URL.
    This is the main endpoint for glasses → backend → glasses communication.
    """
    if not tutor_engine:
        raise HTTPException(status_code=503, detail="Tutor engine not available")

    session_id = get_or_create_session(request.session_id)

    # Get child info if provided (including language preference)
    age = 8
    grade = None
    language = request.language or "en"
    if request.child_id and async_session_factory:
        try:
            async with async_session_factory() as db:
                result = await db.execute(select(ChildDB).where(ChildDB.id == request.child_id))
                child = result.scalar_one_or_none()
                if child:
                    age = child.age
                    grade = child.grade
                    language = child.language or "en"  # Use child's preferred language
        except Exception as e:
            logger.warning(f"Failed to get child info: {e}")

    # Build context with language
    context = {
        "age": age,
        "subject": "general",
        "grade": grade,
        "language": language,  # Include language for multi-lingual support
    }

    try:
        # Generate response
        result = await generate_session_reply(session_id, request.transcript, context)
        params = urlencode(
            {"text": result["response"], "language": language, "session_id": session_id}
        )
        audio_url = f"/api/v1/voice/synthesize?{params}"

        return VoiceQueryResponse(
            response=result["response"],
            response_type=result["response_type"],
            session_id=session_id,
            audio_url=audio_url,
        )

    except TutorProviderError as exc:
        raise HTTPException(503, "The tutor could not provide a reply. Please try again.") from exc


@app.get("/api/v1/voice/synthesize", tags=["Voice"])
async def synthesize_speech(
    text: str,
    voice: str = "child_friendly",
    language: str = "en",  # Language code for multi-language support
    session_id: Optional[str] = None,
    child_id: Optional[str] = None,  # Optional: auto-detect language from child profile
):
    """
    Synthesize text to speech audio in the specified language.

    Returns MP3 or WAV audio for playback on smart glasses speakers.
    Supports 7 languages: en, es, fr, de, zh, hi, ne
    """
    # Get language from child profile if child_id provided
    if child_id and async_session_factory:
        try:
            async with async_session_factory() as db:
                result = await db.execute(select(ChildDB).where(ChildDB.id == child_id))
                child = result.scalar_one_or_none()
                if child and child.language:
                    language = child.language
        except Exception as e:
            logger.warning(f"Failed to get child language: {e}")

    try:
        from src.audio.tts_engine import TTSBackend, TTSConfig, TTSEngine

        try:
            tts = TTSEngine(
                TTSConfig(backend=TTSBackend.EDGE_TTS, language=language, speaking_rate=0.9)
            )
            result = await tts.synthesize(text)
        except (ImportError, RuntimeError):
            tts = TTSEngine(
                TTSConfig(backend=TTSBackend.PYTTSX3, language=language, speaking_rate=0.9)
            )
            result = await tts.synthesize(text)
    except Exception as exc:
        logger.warning("Speech synthesis unavailable: %s", exc)
        raise HTTPException(503, "Speech synthesis is unavailable on this server") from exc

    return Response(
        result.audio_data,
        media_type="audio/mpeg" if result.format == "mp3" else "audio/wav",
        headers={"Content-Disposition": f'attachment; filename="response.{result.format}"'},
    )


# ============================================
# WebSocket Observation Endpoint
# ============================================


@app.websocket("/ws/observe/{session_id}")
async def observation_websocket(
    websocket: WebSocket, session_id: str, child_id: Optional[str] = None
):
    """
    Bidirectional WebSocket for continuous observation mode.

    Protocol:
    - Glasses → Backend: Binary JPEG frames (5 FPS)
    - Backend → Glasses: JSON events + binary audio chunks

    Frame format (binary):
    [1 byte type=0x01][4 bytes frame_id][8 bytes timestamp_ms][N bytes JPEG]

    Event format (JSON):
    {"event_type": "intervention", "payload": {...}, "timestamp": ...}
    """

    # Create frame handler callback
    async def on_frame(frame: FrameMessage):
        """Process incoming frames for struggle detection."""
        # TODO: Integrate with ContinuousObserver (Task 2.2)
        # For now, log frame reception
        logger.debug(f"Frame {frame.frame_id} received: {len(frame.data)} bytes")

    # Create handler
    handler = GlassesWebSocketHandler(session_id=session_id, child_id=child_id, on_frame=on_frame)

    try:
        # Store handler
        observation_handlers[session_id] = handler

        # Connect and accept WebSocket
        await handler.connect(websocket)

        # Start observation mode
        await handler.start_observation()

        # Keep connection alive until disconnected
        # The receive_loop in the handler manages this
        while handler.state.value == "observing":
            await asyncio.sleep(1)

    except WebSocketDisconnect:
        logger.info(f"Observation WebSocket disconnected: {session_id}")

    except Exception as e:
        logger.error(f"Observation WebSocket error: {e}")

    finally:
        # Cleanup
        if session_id in observation_handlers:
            del observation_handlers[session_id]
        await handler.disconnect()


@app.get("/api/v1/observation/sessions", tags=["Monitoring"])
async def list_observation_sessions():
    """List active observation sessions."""
    return {
        "active_sessions": [
            {"session_id": sid, "child_id": h.child_id, "state": h.state.value, **h.get_stats()}
            for sid, h in observation_handlers.items()
        ],
        "total": len(observation_handlers),
    }


@app.get("/api/v1/observation/sessions/{session_id}", tags=["Monitoring"])
async def get_observation_session(session_id: str):
    """Get details of a specific observation session."""
    if session_id not in observation_handlers:
        raise HTTPException(status_code=404, detail="Observation session not found")

    handler = observation_handlers[session_id]
    return handler.get_stats()


@app.post("/api/v1/observation/sessions/{session_id}/stop", tags=["Monitoring"])
async def stop_observation_session(session_id: str):
    """Stop an active observation session."""
    if session_id not in observation_handlers:
        raise HTTPException(status_code=404, detail="Observation session not found")

    handler = observation_handlers[session_id]
    await handler.stop_observation()

    return {"status": "stopped", "session_id": session_id, **handler.get_stats()}


# ============================================
# Parent Live Monitoring WebSocket Endpoint
# ============================================


async def get_monitored_child(parent_id: Optional[str], session_id: str) -> Optional[ChildDB]:
    """Look up the permitted child and their settings together."""
    session = session_broadcasters.get(session_id) or observation_handlers.get(session_id)
    if not parent_id or session is None or not session.child_id or async_session_factory is None:
        return None

    try:
        async with async_session_factory() as db:
            result = await db.execute(
                select(ChildDB).where(
                    ChildDB.id == session.child_id,
                    ChildDB.parent_id == parent_id,
                    ChildDB.allow_remote_monitoring.is_(True),
                )
            )
            return result.scalar_one_or_none()
    except Exception as exc:
        logger.warning("Could not check access to the monitored child: %s", exc)
        return None


async def get_or_create_broadcaster(
    session_id: str, child_id: str, child_language: str = "en"
) -> SessionBroadcaster:
    """Get existing broadcaster or create new one."""
    if session_id not in session_broadcasters:
        broadcaster = SessionBroadcaster(
            session_id=session_id,
            child_id=child_id,
            child_language=child_language,
        )
        session_broadcasters[session_id] = broadcaster

        # Link to existing glasses handler if one exists
        if session_id in observation_handlers:
            await broadcaster.set_glasses_handler(observation_handlers[session_id])

    return session_broadcasters[session_id]


@app.websocket("/ws/parent/{session_id}")
async def parent_stream_websocket(
    websocket: WebSocket,
    session_id: str,
    token: Optional[str] = None,
    notify_child: bool = True,
):
    """
    Parent app connects to watch child's observation session.

    Args:
        websocket: WebSocket connection
        session_id: Observation session ID
        token: Parent identifier supplied by the prototype
        notify_child: Whether to notify child when parent connects

    Protocol:
    - Parent receives: JPEG frames (quality-adjusted) + observation events
    - Parent sends: Voice messages, text guidance, encouragement

    Message formats:
    - Outgoing frames: Binary JPEG data
    - Outgoing events: JSON {"type": "...", "payload": {...}}
    - Incoming messages: JSON {"type": "text_message|voice_message|encouragement", "content": "..."}
    """
    # The prototype supplies a parent ID. The backend has no account authentication yet.
    parent_id = token
    child = await get_monitored_child(parent_id, session_id)
    if child is None:
        await websocket.close(code=4003, reason="Unauthorized: Cannot access this session")
        return

    effective_notify_child = notify_child and child.notify_child_on_connect
    broadcaster = await get_or_create_broadcaster(session_id, child.id, child.language or "en")

    # Create parent handler
    parent_handler = ParentWebSocketHandler(
        parent_id=parent_id,
        session_id=session_id,
        notify_child=effective_notify_child,
    )

    try:
        # Connect WebSocket
        await parent_handler.connect(websocket)

        # Add to broadcaster
        broadcaster.add_parent(parent_handler)

        logger.info(f"Parent {parent_id} connected to session {session_id}")

        # Keep connection alive
        while parent_handler._connected:
            await asyncio.sleep(1)

    except WebSocketDisconnect:
        logger.info(f"Parent WebSocket disconnected: {parent_id}")

    except Exception as e:
        logger.error(f"Parent WebSocket error: {e}")

    finally:
        # Cleanup
        broadcaster.remove_parent(parent_handler)
        await parent_handler.disconnect()

        # Remove broadcaster if no more clients
        if not broadcaster.parent_handlers and broadcaster.glasses_handler is None:
            if session_id in session_broadcasters:
                del session_broadcasters[session_id]


@app.get("/api/v1/parent/sessions", tags=["Monitoring"])
async def list_parent_sessions(parent_id: Optional[str] = None):
    """
    List observation sessions available for parent monitoring.

    Args:
        parent_id: Parent identifier supplied by the prototype
    """
    available_sessions = []

    for session_id, handler in list(observation_handlers.items()):
        child_id = handler.child_id

        # Check if parent has access
        if await get_monitored_child(parent_id, session_id) is None:
            continue

        broadcaster = session_broadcasters.get(session_id)
        session_info = {
            "session_id": session_id,
            "child_id": child_id,
            "state": handler.state.value,
            "frame_count": handler.frame_count,
            "connected_at": handler.connected_at,
            "parent_count": len(broadcaster.parent_handlers) if broadcaster else 0,
        }
        available_sessions.append(session_info)

    return {"sessions": available_sessions, "total": len(available_sessions)}


@app.get("/api/v1/parent/sessions/{session_id}", tags=["Monitoring"])
async def get_parent_session_details(session_id: str, parent_id: Optional[str] = None):
    """Get details of a specific session for parent monitoring."""
    if session_id not in observation_handlers:
        raise HTTPException(status_code=404, detail="Session not found")

    # Verify access
    if await get_monitored_child(parent_id, session_id) is None:
        raise HTTPException(status_code=403, detail="Not authorized to view this session")

    handler = observation_handlers[session_id]
    broadcaster = session_broadcasters.get(session_id)

    return {
        "session_id": session_id,
        "child_id": handler.child_id,
        "state": handler.state.value,
        "glasses_stats": handler.get_stats(),
        "broadcaster_stats": broadcaster.get_stats() if broadcaster else None,
    }


# Error handlers
@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    """Handle uncaught exceptions."""
    logger.error(f"Unhandled error: {exc}")
    return JSONResponse(status_code=500, content={"detail": "An internal error occurred"})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "src.api.main:app",
        host=os.getenv("EDULENS_API_HOST", "0.0.0.0"),
        port=int(os.getenv("EDULENS_API_PORT", "8000")),
        reload=True,
    )
