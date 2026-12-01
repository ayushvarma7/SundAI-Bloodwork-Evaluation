"""The disk cache must answer a repeated identical request without calling the API."""
import asyncio

from pydantic import BaseModel

from app import llm
from app.config import settings
from app.models import Usage


class Out(BaseModel):
    text: str


def test_identical_request_hits_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", tmp_path)
    monkeypatch.setattr(settings, "mock_llm", False)
    monkeypatch.setattr(settings, "llm_cache", True)
    monkeypatch.setattr(settings, "provider", "anthropic")
    calls = []

    async def fake_api(**kw):
        calls.append(kw)
        return Out(text="answer"), Usage(calls=1, input_tokens=10, output_tokens=5,
                                         cache_read_input_tokens=0, cache_creation_input_tokens=0,
                                         est_cost_usd=0.01)

    monkeypatch.setattr(llm, "_call_api", fake_api)
    kw = dict(system="s", context="c", instruction="i", schema=Out)

    first, u1 = asyncio.run(llm.call_structured(**kw))
    second, u2 = asyncio.run(llm.call_structured(**kw))
    assert first == second == Out(text="answer")
    assert len(calls) == 1                      # second call served from disk
    assert u1.est_cost_usd == 0.01 and u2.est_cost_usd == 0

    asyncio.run(llm.call_structured(**{**kw, "instruction": "different"}))
    assert len(calls) == 2                      # different prompt → new call
