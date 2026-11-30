"""Gemini / Groq path: JSON is validated against the schema, and a bad reply is retried with the errors."""
import asyncio

from pydantic import BaseModel

from app import config, llm
from app.config import settings


class Out(BaseModel):
    text: str
    n: int


def _reply(content: str) -> dict:
    return {"choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5}}


def test_openai_compat_retries_invalid_json(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", tmp_path)
    monkeypatch.setattr(settings, "mock_llm", False)
    monkeypatch.setattr(settings, "provider", "gemini")
    monkeypatch.setattr(settings, "api_key", "test-key")
    sent = []
    replies = iter([_reply('{"text": "hi"}'), _reply('```json\n{"text": "hi", "n": 2}\n```')])

    async def fake_post(model, messages):
        sent.append(messages)
        return next(replies)

    monkeypatch.setattr(llm, "_post_chat", fake_post)
    out, usage = asyncio.run(llm.call_structured(system="s", context="c", instruction="i", schema=Out))
    assert out == Out(text="hi", n=2)
    assert usage.calls == 2 and usage.input_tokens == 20 and usage.est_cost_usd == 0
    assert "JSON Schema" in sent[0][0]["content"]          # schema is in the system prompt
    assert "invalid" in sent[1][-1]["content"]             # second try sees the validation error


def test_provider_auto_detect(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.setitem(config._KEYS, "anthropic", "")
    monkeypatch.setitem(config._KEYS, "gemini", "")
    monkeypatch.setitem(config._KEYS, "groq", "gk")
    assert config._provider() == "groq"
    monkeypatch.setitem(config._KEYS, "gemini", "g")
    assert config._provider() == "gemini"
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    assert config._provider() == "groq"
