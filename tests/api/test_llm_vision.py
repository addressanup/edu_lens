"""Tests for multimodal LLM service support (DeepSeek vision)."""

import json

import httpx
import pytest

from src.ai.llm_service import (
    DeepSeekProvider,
    LLMConfig,
    LLMMessage,
    LLMProvider,
    LLMResponse,
    LLMService,
)


def make_image_message() -> LLMMessage:
    return LLMMessage(
        role="user",
        content=[
            {"type": "text", "text": "What is this?"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}},
        ],
    )


class TestLLMMessageMultimodal:
    def test_text_only_message(self):
        msg = LLMMessage(role="user", content="hello")
        assert not msg.has_image()
        assert msg.text == "hello"
        assert msg.to_api_dict() == {"role": "user", "content": "hello"}

    def test_multimodal_message_helpers(self):
        msg = make_image_message()
        assert msg.has_image()
        assert msg.text == "What is this?"

    def test_multimodal_serialization_preserves_blocks(self):
        d = make_image_message().to_api_dict()
        assert d["role"] == "user"
        assert isinstance(d["content"], list)
        assert d["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,QUJD"

    def test_name_field_serialized(self):
        msg = LLMMessage(role="user", content="hi", name="child")
        assert msg.to_api_dict()["name"] == "child"


class TestGenerateWithImage:
    @pytest.fixture
    def capturing_service(self):
        """LLMService whose provider records calls instead of hitting network."""
        svc = LLMService(provider="deepseek")
        captured = {}

        class FakeProvider:
            vision_model = DeepSeekProvider.VISION_MODEL

            async def generate(self, messages, **kwargs):
                captured["messages"] = messages
                captured["model"] = kwargs.get("model")
                return LLMResponse(
                    content="ok",
                    model=kwargs.get("model"),
                    provider=LLMProvider.DEEPSEEK,
                )

        svc._provider = FakeProvider()
        svc.captured = captured
        return svc

    @pytest.mark.asyncio
    async def test_builds_vision_payload(self, capturing_service):
        resp = await capturing_service.generate_with_image(
            prompt="describe",
            image_base64="QUJD",
            detail="low",
        )
        assert resp.content == "ok"
        assert capturing_service.captured["model"] == "deepseek-flash"

        blocks = capturing_service.captured["messages"][-1].content
        assert blocks[0] == {"type": "text", "text": "describe"}
        url = blocks[1]["image_url"]["url"]
        assert url.startswith("data:image/jpeg;base64,")
        assert url.endswith("QUJD")
        assert blocks[1]["image_url"]["detail"] == "low"

    @pytest.mark.asyncio
    async def test_system_message_prepended(self, capturing_service):
        await capturing_service.generate_with_image(
            prompt="q", image_base64="QUJD", system="strict json"
        )
        messages = capturing_service.captured["messages"]
        assert messages[0].role == "system"
        assert messages[0].content == "strict json"
        assert messages[-1].role == "user"

    @pytest.mark.asyncio
    async def test_history_included_before_user(self, capturing_service):
        history = [
            LLMMessage(role="user", content="hi"),
            LLMMessage(role="assistant", content="hello!"),
        ]
        await capturing_service.generate_with_image(
            prompt="q", image_base64="QUJD", history=history
        )
        messages = capturing_service.captured["messages"]
        assert len(messages) == 3
        assert messages[0].content == "hi"
        assert messages[1].content == "hello!"

    @pytest.mark.asyncio
    async def test_rejects_non_vision_provider(self):
        svc = LLMService(provider="anthropic")

        class NoVision:
            pass

        svc._provider = NoVision()
        with pytest.raises(ValueError, match="does not support vision"):
            await svc.generate_with_image(prompt="q", image_base64="QUJD")


class TestSafetyFilterWithImages:
    @pytest.mark.asyncio
    async def test_system_prompt_added_without_breaking_image_blocks(self):
        config = LLMConfig(provider=LLMProvider.DEEPSEEK, safety_filter=True)
        provider = DeepSeekProvider(config)

        messages = [make_image_message()]
        filtered = provider._apply_safety_filter(messages)

        assert filtered[0].role == "system"
        assert filtered[1].has_image()


@pytest.mark.asyncio
async def test_deepseek_vision_stream_preserves_image_and_closes_on_interrupt(monkeypatch):
    import openai

    requests = []

    def respond(request):
        assert request.method == "POST" and str(request.url) == "https://api.deepseek.com/chat/completions"
        requests.append(json.loads(request.content))
        chunk = {"id": "lesson", "created": 1, "model": "deepseek-flash", "object": "chat.completion.chunk",
                 "choices": [{"index": 0, "delta": {"content": "First sentence."}}]}
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
                              text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    sdk = openai.AsyncOpenAI
    monkeypatch.setattr(openai, "AsyncOpenAI", lambda **kwargs: sdk(http_client=client, **kwargs))
    service = LLMService(provider="deepseek", api_key="local-test")
    stream = service.generate_stream([make_image_message()], model=service._provider.vision_model)
    assert await anext(stream) == "First sentence."
    await stream.aclose()
    assert client.is_closed
    call, = requests
    assert call["stream"] and call["model"] == service._provider.vision_model
    assert "AI tutor for children" in call["messages"][0]["content"]
    assert call["messages"][-1]["content"] == make_image_message().content
