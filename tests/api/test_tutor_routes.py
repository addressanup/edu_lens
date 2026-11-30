"""Exercise the actual FastAPI routes with a local provider double."""

import io
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from src.ai.llm_service import LLMResponse, LLMProvider, LLMService


@pytest.fixture
def tutor_client(monkeypatch):
    from src.api.main import app

    # Only in-memory conversations are used here. Ignore any developer credentials.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only")
    generate = AsyncMock(
        return_value=LLMResponse(
            content="Which part would you like to try first?",
            model="test",
            provider=LLMProvider.DEEPSEEK,
        )
    )
    monkeypatch.setattr(LLMService, "generate", generate)
    with TestClient(app) as client:
        yield client, generate


def test_demo_and_service_index(tutor_client):
    client, _ = tutor_client
    assert client.get("/").json()["demo"] == "/demo"
    page = client.get("/", headers={"Accept": "text/html"})
    assert page.url.path == "/demo"
    assert 'id="tutorForm"' in page.text


def test_text_reply_history_belongs_to_session(tutor_client):
    client, generate = tutor_client
    endpoint = "/api/v1/tutor/query"
    a = client.post(endpoint, json={"query": "Help me compare triangles"}).json()
    assert a["response_type"] == "hint"
    b = client.post(endpoint, json={"query": "What is a number line?"}).json()
    assert a["session_id"] != b["session_id"]
    messages = generate.call_args.args[0]
    assert all("triangles" not in m.text for m in messages)
    follow_up = client.post(endpoint, json={"query": "Which side?", "session_id": a["session_id"]})
    assert follow_up.status_code == 200
    assert any("triangles" in m.text for m in generate.call_args.args[0])
    assert client.get(f"/api/v1/session/{a['session_id']}").json()["history_count"] == 2
    assert client.delete(f"/api/v1/session/{a['session_id']}").is_success


def test_failed_provider_turn_is_not_an_answer(tutor_client):
    client, generate = tutor_client
    generate.side_effect = RuntimeError("Provider is offline")
    result = client.post("/api/v1/tutor/query", json={"query": "Help me compare lengths"})
    assert result.status_code == 503


def test_rejected_retry_never_reaches_the_student(tutor_client, monkeypatch):
    from src.ai.response_validator import ResponseValidator

    client, generate = tutor_client
    monkeypatch.setattr(
        ResponseValidator,
        "validate_response",
        lambda *args, **kwargs: {"is_valid": False, "issues": ["rejected"]},
    )
    result = client.post(
        "/api/v1/tutor/query", json={"query": "Help me compare lengths", "session_id": "retry"}
    )
    assert generate.call_count == 2
    assert result.status_code == 503
    assert client.get("/api/v1/session/retry").json()["history_count"] == 0


def test_one_shot_vision_uses_configured_provider(tutor_client):
    client, generate = tutor_client
    img = io.BytesIO()
    Image.new("RGB", (10, 10), "white").save(img, format="PNG")
    result = client.post(
        "/api/v1/tutor/vision", files={"image": ("test.png", img.getvalue(), "image/png")}
    )
    assert result.status_code == 200
    assert result.json()["model"] == "test"
    assert generate.call_args.args[0][-1].has_image()


def test_image_and_voice_use_the_tutor_context(tutor_client, monkeypatch):
    from src.vision.ocr_engine import OCREngine, OCRResult

    client, generate = tutor_client
    monkeypatch.setattr(
        OCREngine, "extract_structured_content", lambda self, img: OCRResult(full_text="Two halves")
    )
    img = io.BytesIO()
    Image.new("RGB", (10, 10), "white").save(img, format="PNG")
    result = client.post(
        "/api/v1/tutor/image", files={"image": ("test.png", img.getvalue(), "image/png")}
    )
    assert result.status_code == 200
    assert result.json()["extracted_text"] == "Two halves"
    voice = client.post(
        "/api/v1/voice/query",
        json={
            "transcript": "Can you help?",
            "session_id": result.json()["session_id"],
            "language": "ne",
        },
    )
    assert voice.status_code == 200
    assert "language=ne" in voice.json()["audio_url"]
    assert "(ne)" in generate.call_args.args[0][-1].text


@pytest.mark.parametrize("age", [8, 13, 16, 18])
def test_school_ages_and_optional_grade(tutor_client, age):
    client, generate = tutor_client
    data = {"query": "How do I compare the slopes of two lines?", "student_age": age, "subject": "math"}
    assert client.post("/api/v1/tutor/query", json=data).status_code == 200
    prompt = generate.call_args.args[0][-1].text
    assert f"{age}-year-old student" in prompt and "in grade 3" not in prompt
    assert client.post("/api/v1/tutor/query", json={**data, "student_grade": "10"}).status_code == 200
    assert "in grade 10" in generate.call_args.args[0][-1].text
    assert client.post("/api/v1/tutor/query", json={**data, "student_age": 19}).status_code == 422
