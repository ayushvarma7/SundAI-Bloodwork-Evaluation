"""Part 1's CachedLLM on model profiles (VibeCoded PR-002, ADR P2-013).

Unit tests inject a fake LiteLLM router. The live test (`local_llm`) extracts one synthetic patient's notes with
gemma3:4b on Ollama and runs only with `-m local_llm`."""
from __future__ import annotations

import json

import pytest

from accum import config
from accum.llm_cache import CachedLLM, LLMCache, LLMUnavailable
from accum.llm_router import PROFILE_ENV
from tests.part2.test_llm_router import FakeRouter, _ollama_has, _resp

SCHEMA = {"type": "object", "required": ["facts"], "properties": {"facts": {"type": "array"}}}
REPLY = json.dumps({"facts": [{"concept_id": "c.hba1c", "value_number": 7.4}]})


def _llm(tmp_path, reply=None, profile="local", **kw):
    router = FakeRouter(None, reply if reply is not None else [_resp(REPLY)])
    llm = CachedLLM(cache=LLMCache(tmp_path / "c"), profile=profile, router_factory=lambda spec: router, **kw)
    return llm, router


@pytest.mark.unit
def test_default_profile_keeps_the_claude_model_cache_and_key():
    llm = CachedLLM()
    assert llm.profile.name == "claude" and llm._backend is None
    assert llm.model == config.get("llm.model")
    assert str(llm.cache.dir).endswith("tests/fixtures/llm_cache")
    req = llm.request_for(system="s", user="u", schema=SCHEMA, prompt_version="p@1", registry_version=3)
    assert req == {"model": config.get("llm.model"), "effort": config.get("llm.effort"), "prompt_version": "p@1",
                   "registry_version": 3, "system": "s", "user": "u", "schema": SCHEMA}


@pytest.mark.unit
def test_env_var_selects_the_local_profile(monkeypatch):
    monkeypatch.setenv(PROFILE_ENV, "local")
    llm = CachedLLM()
    assert llm.model == "ollama_chat/gemma3:4b"
    assert str(llm.cache.dir).endswith("var/llm_cache/part1/local")
    assert llm.missing_credentials() == []


@pytest.mark.unit
def test_litellm_extraction_call_sends_the_schema_and_caches(tmp_path):
    llm, router = _llm(tmp_path)
    out = llm.complete_json(system="extract", user="note text", schema=SCHEMA, prompt_version="notes@1")
    again = llm.complete_json(system="extract", user="note text", schema=SCHEMA, prompt_version="notes@1")
    kw = router.calls[0]
    assert kw["model"] == "default#0" and kw["max_tokens"] == 4000
    assert kw["response_format"]["json_schema"]["schema"] == SCHEMA
    assert kw["messages"] == [{"role": "system", "content": "extract"}, {"role": "user", "content": "note text"}]
    assert out == again == {"facts": [{"concept_id": "c.hba1c", "value_number": 7.4}]}
    assert len(router.calls) == 1 and llm.network_calls == 1          # the second call replayed from the cache


@pytest.mark.unit
def test_truncated_and_invalid_replies_raise_the_same_error_types_as_before(tmp_path):
    llm, _ = _llm(tmp_path, [_resp(REPLY[:10], finish="length")])
    with pytest.raises(RuntimeError, match="truncated at max_tokens"):
        llm.complete_json(system="s", user="u", schema=SCHEMA)
    llm, _ = _llm(tmp_path, [_resp("I cannot help with that.")])
    with pytest.raises(ValueError, match="not a JSON object"):
        llm.complete_json(system="s", user="u2", schema=SCHEMA)


@pytest.mark.unit
def test_ollama_down_means_unavailable(tmp_path):
    class APIConnectionError(Exception):
        pass

    llm, _ = _llm(tmp_path, [APIConnectionError("connection refused")])
    with pytest.raises(LLMUnavailable):
        llm.complete_json(system="s", user="u", schema=SCHEMA)


@pytest.mark.unit
def test_free_profile_without_keys_is_unavailable(monkeypatch, tmp_path):
    pytest.importorskip("litellm")
    config.settings()   # load .env first, so the deletions below stick
    for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    llm = CachedLLM(cache=LLMCache(tmp_path / "c"), profile="free")
    with pytest.raises(LLMUnavailable, match="GEMINI_API_KEY"):
        llm.complete_json(system="s", user="u", schema=SCHEMA)


@pytest.mark.local_llm
def test_live_note_extraction_with_gemma(tmp_path, request):
    """Real extraction of SYN-001's notes through NotesExtractor on gemma3:4b. Prints note vs facts and the
    precision/recall against the golden labels. No quality threshold: this proves the plumbing, not the model."""
    if "local_llm" not in (request.config.option.markexpr or ""):
        pytest.skip("live Ollama test; run with -m local_llm")
    if not _ollama_has("gemma3:4b"):
        pytest.skip("Ollama with gemma3:4b not available (ollama pull gemma3:4b)")
    from accum.context import Context
    from accum.fixtures import load_spec, match, put_documents
    from accum.ingest.unstructured.notes import NotesExtractor
    from accum.pipeline import commit

    llm = CachedLLM(cache=LLMCache(tmp_path / "c"), profile="local", mode="off")
    ctx = Context.create(workspace=tmp_path / "ws", namespace="mem", factstore="memory", llm=llm)
    try:
        spec = load_spec("SYN-001")
        lp = put_documents(ctx, spec)
        ex = NotesExtractor(ctx)
        facts = []
        for key in sorted(lp.order, key=lambda k: lp.docs[k].authored_at):
            doc = lp.docs[key]
            out = ex.extract(doc)
            text = ctx.rawstore.text(doc.doc_id)
            print(f"\n--- {key}: {text[:160]!r}...")
            for f in out.facts:
                print(f"    -> {f.concept_id} {f.assertion if hasattr(f, 'assertion') else ''} value={f.value!r}")
            facts += out.facts
            commit(ctx, doc, out.facts, out.corrections, at=doc.received_at, embed=True)
        m = match(spec, facts, ctx.registry, {k: d.doc_id for k, d in lp.docs.items()})
        print(f"\nSYN-001 on gemma3:4b: {len(facts)} facts, precision={m['precision']:.2f} recall={m['recall']:.2f} "
              f"(tp={m['tp']} fp={m['fp']} fn={m['fn']}); network calls={llm.network_calls}")
        assert llm.network_calls >= 1 and facts
    finally:
        ctx.close()


@pytest.mark.unit
def test_litellm_profile_key_records_the_deployment_reasoning_effort(monkeypatch):
    """PR-008: Part 1 keys a litellm call by its deployment's reasoning_effort (groq: medium, same as llm.effort, so
    existing keys stay valid); a profile without one falls back to llm.effort."""
    from accum.llm_cache import CachedLLM

    groq = CachedLLM(profile="groq", router_factory=lambda spec: None)
    assert groq.effort == "medium"
    assert groq.request_for(system="s", user="u", schema={})["effort"] == "medium"
    local = CachedLLM(profile="local", router_factory=lambda spec: None)
    assert local.effort == config.get("llm.effort")
