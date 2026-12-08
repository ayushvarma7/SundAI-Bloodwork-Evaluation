"""Model router (accum/llm_router.py) and RealLLM profiles (VibeCoded PR-001).

Unit tests inject a fake LiteLLM router; nothing here needs a key. The one live test (`local_llm`) calls Ollama on
this machine and runs only when selected with `-m local_llm`."""
from __future__ import annotations

import copy
import json
import socket
import urllib.request
from types import SimpleNamespace

import jsonschema
import pytest

from accum.llm_cache import LLMUnavailable
from accum.llm_router import (PROFILE_ENV, SCHEMA_INSTRUCTION, LiteLLMBackend, ProfileError, parse_json,
                              resolve_profile, router_spec)
from act.config_loader import ConfigError, load_config
from act.llm.client import LLMRequest, RealLLM

from tests.part2.helpers import fixture_cfg

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["draft_nonce", "actions"],
          "properties": {"draft_nonce": {"type": "string"},
                         "actions": {"type": "array", "items": {
                             "type": "object", "additionalProperties": False,
                             "required": ["action_type", "target", "retest_days"],
                             "properties": {"action_type": {"enum": ["repeat_test", "monitor", "no_action"]},
                                            "target": {"type": "string"},
                                            "retest_days": {"type": "integer"}}}}}}


def _req(tier="doctor", blocks=("CASE CARD: HbA1c 7.4 % (H) [f1]", "LENS: none", "NONCE ab12cd34ef56")):
    return LLMRequest(role="doctor", tier=tier, system="You are one doctor on a panel.", blocks=list(blocks),
                      schema=SCHEMA, prompt_version="doctor@test", meta={"doctor_id": "generalist"})


class FakeRouter:
    """LiteLLM-Router-shaped: records completion() kwargs, answers from a queue."""

    def __init__(self, spec, replies):
        self.spec, self.replies, self.calls = spec, list(replies), []

    def completion(self, **kw):
        self.calls.append(kw)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _resp(content, served="ollama_chat/gemma3:4b", finish="stop", usage=(120, 30)):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish)],
                           usage=SimpleNamespace(prompt_tokens=usage[0], completion_tokens=usage[1],
                                                 prompt_tokens_details=None),
                           model=served.split("/", 1)[-1], _hidden_params={"litellm_model_name": served})


GOOD = json.dumps({"draft_nonce": "ab12cd34ef56", "actions": [
    {"action_type": "repeat_test", "target": "hba1c", "retest_days": 84}]})


@pytest.fixture()
def models():
    from accum import config

    config.settings()   # load .env now, so a test that deletes a provider key is not undone by a later load
    return copy.deepcopy(fixture_cfg().models)


# ------------------------------------------------------------------------------------------- profile selection

@pytest.mark.unit
def test_default_profile_is_claude_with_the_configured_tiers(models):
    llm = RealLLM(models)
    assert llm.profile.name == "claude" and llm.profile.backend == "anthropic"
    assert {t: llm.model_for(t) for t in ("cheap", "doctor", "adjudicator")} == models["tiers"]
    assert str(llm.cache.dir).endswith("tests/fixtures/llm_cache/part2")


@pytest.mark.unit
def test_claude_cache_key_is_identical_to_the_pre_router_key(models):
    """Recorded Claude responses must keep replaying: the claude profile's request key is byte-identical to the
    key RealLLM built before profiles existed (model and effort straight from the top-level maps)."""
    req = _req()
    llm = RealLLM(models, registry_version=7)
    before = {"model": models["tiers"]["doctor"], "effort": models.get("effort", {}).get("doctor"),
              "prompt_version": req.prompt_version, "registry_version": 7, "system": req.system,
              "blocks": req.blocks, "schema": req.schema}
    assert llm.request_key(req) == before
    assert llm.cache.key_for(llm.request_key(req)) == llm.cache.key_for(before)


@pytest.mark.unit
def test_env_var_selects_the_local_profile(models, monkeypatch):
    monkeypatch.setenv(PROFILE_ENV, "local")
    llm = RealLLM(models)
    assert llm.profile.backend == "litellm"
    assert llm.model_for("doctor") == "ollama_chat/gemma3:4b"
    assert str(llm.cache.dir).endswith("var/llm_cache/part2/local")   # never the committed Claude cache
    assert llm.missing_credentials() == []                             # Ollama needs no key


@pytest.mark.unit
def test_explicit_profile_argument_beats_the_env_var(models, monkeypatch):
    monkeypatch.setenv(PROFILE_ENV, "local")
    assert RealLLM(models, profile="claude").profile.backend == "anthropic"


@pytest.mark.unit
def test_unknown_profile_fails_at_config_load(monkeypatch):
    monkeypatch.setenv(PROFILE_ENV, "no_such_profile")
    with pytest.raises(ConfigError, match="unknown model profile 'no_such_profile'"):
        load_config()


@pytest.mark.unit
def test_profile_missing_a_tier_is_rejected(models):
    models["profiles"]["broken"] = {"backend": "litellm", "tiers": {"cheap": ["ollama_chat/gemma3:4b"]}}
    with pytest.raises(ProfileError, match="missing tiers: doctor, adjudicator"):
        resolve_profile(models, "broken", required_tiers=("cheap", "doctor", "adjudicator"))


@pytest.mark.unit
def test_router_spec_orders_fallbacks_and_fills_ollama_base(models, monkeypatch):
    monkeypatch.delenv("OLLAMA_API_BASE", raising=False)
    spec = router_spec(resolve_profile(models, "free"))
    names = [m["model_name"] for m in spec["model_list"]]
    assert names[:3] == ["cheap#0", "cheap#1", "cheap#2"]
    assert {"cheap#0": ["cheap#1", "cheap#2"]} in spec["fallbacks"]
    last = spec["model_list"][2]["litellm_params"]
    assert last["model"] == "ollama_chat/gemma3:4b" and last["api_base"] == "http://localhost:11434"
    assert last["num_ctx"] == 16384                                   # passed through to Ollama
    assert "api_base" not in spec["model_list"][0]["litellm_params"]  # cloud providers keep their own


# ------------------------------------------------------------------------------------------- LiteLLM call path

@pytest.mark.unit
def test_litellm_call_sends_the_schema_and_maps_usage(models, tmp_path):
    routers = []

    def factory(spec):
        routers.append(FakeRouter(spec, [_resp(GOOD)]))
        return routers[0]

    llm = RealLLM(models, profile="local", router_factory=factory, cache_dir=str(tmp_path / "c"))
    res = llm.call(_req())
    kw = routers[0].calls[0]
    assert kw["model"] == "doctor#0"
    assert kw["response_format"] == {"type": "json_schema",
                                     "json_schema": {"name": "output", "schema": SCHEMA, "strict": False}}
    assert kw["messages"][0] == {"role": "system", "content": "You are one doctor on a panel."}
    assert kw["messages"][1]["content"] == "\n\n".join(_req().blocks)
    assert kw["max_tokens"] == 3000                                   # the local profile's doctor cap
    assert res.data["draft_nonce"] == "ab12cd34ef56" and res.error is None
    assert res.usage == {"input_tokens": 120, "output_tokens": 30, "cache_read_input_tokens": 0,
                         "cache_creation_input_tokens": 0}
    assert res.model == "ollama_chat/gemma3:4b"


@pytest.mark.unit
def test_cache_replays_with_the_served_model_and_no_second_call(models, tmp_path):
    router = FakeRouter(None, [_resp(GOOD, served="ollama_chat/mistral")])   # answered by the fallback
    llm = RealLLM(models, profile="local", router_factory=lambda spec: router, cache_dir=str(tmp_path / "c"))
    first = llm.call(_req(tier="adjudicator"))
    again = llm.call(_req(tier="adjudicator"))
    assert first.model == "ollama_chat/mistral"                       # Q8: the model that actually answered
    assert again.cache_hit and again.model == "ollama_chat/mistral" and again.data == first.data
    assert len(router.calls) == 1 and llm.network_calls == 1


@pytest.mark.unit
def test_model_without_schema_support_gets_the_schema_in_the_prompt(models, tmp_path):
    models["profiles"]["plain"] = {"backend": "litellm",
                                   "tiers": {t: ["acme/plain-model"] for t in ("cheap", "doctor", "adjudicator")}}
    router = FakeRouter(None, [_resp("```json\n" + GOOD + "\n```", served="acme/plain-model")])
    llm = RealLLM(models, profile="plain", router_factory=lambda spec: router, cache_dir=str(tmp_path / "c"))
    res = llm.call(_req())
    kw = router.calls[0]
    assert kw["response_format"] == {"type": "json_object"}
    assert SCHEMA_INSTRUCTION.strip() in kw["messages"][0]["content"]
    assert json.dumps(SCHEMA, sort_keys=True) in kw["messages"][0]["content"]
    assert res.data["actions"][0]["target"] == "hba1c"                # the fence was stripped


@pytest.mark.unit
def test_truncated_output_is_an_invalid_result_not_a_parse(models, tmp_path):
    router = FakeRouter(None, [_resp(GOOD[:20], finish="length")])
    llm = RealLLM(models, profile="local", router_factory=lambda spec: router, cache_dir=str(tmp_path / "c"))
    res = llm.call(_req())
    assert res.data is None and res.error == "invalid_json" and res.raw == "truncated at max_tokens"
    assert not list((tmp_path / "c").glob("*.json"))                 # failures are never cached


@pytest.mark.unit
def test_connection_failure_means_unavailable(models, tmp_path):
    class APIConnectionError(Exception):
        pass

    router = FakeRouter(None, [APIConnectionError("connection refused")])
    llm = RealLLM(models, profile="local", router_factory=lambda spec: router, cache_dir=str(tmp_path / "c"))
    with pytest.raises(LLMUnavailable, match="every deployment failed"):
        llm.call(_req())


@pytest.mark.unit
def test_free_profile_reports_missing_provider_keys(models, monkeypatch, tmp_path):
    pytest.importorskip("litellm")
    for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    llm = RealLLM(models, profile="free", cache_dir=str(tmp_path / "c"))
    # only the keys of each tier's PRIMARY deployment count; since PR-006 every primary of `free` is on Groq
    primaries = {deps[0].model.split("/", 1)[0] for deps in llm.profile.tiers.values()}
    assert primaries == {"groq"}
    assert llm.missing_credentials() == ["GROQ_API_KEY"]
    with pytest.raises(LLMUnavailable, match="GROQ_API_KEY"):
        llm.call(_req())
    monkeypatch.setenv("GROQ_API_KEY", "x")
    assert llm.missing_credentials() == []


@pytest.mark.unit
def test_litellm_backend_refuses_an_anthropic_profile(models):
    with pytest.raises(ProfileError):
        LiteLLMBackend(resolve_profile(models, "claude"))


@pytest.mark.unit
@pytest.mark.parametrize("text,expected", [
    ('{"a": 1}', {"a": 1}),
    ('```json\n{"a": 1}\n```', {"a": 1}),
    ('Sure! Here it is: {"a": {"b": 2}} Hope that helps.', {"a": {"b": 2}}),
    ("[1, 2]", None),
    ("not json", None),
    ("", None),
])
def test_parse_json(text, expected):
    assert parse_json(text) == expected


# ------------------------------------------------------------------------------------------- live (opt-in)

def _ollama_has(model: str) -> bool:
    try:
        with socket.create_connection(("localhost", 11434), timeout=1.0):
            pass
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3) as r:
            return any(m["name"] == model for m in json.load(r)["models"])
    except OSError:
        return False


@pytest.mark.local_llm
def test_live_ollama_returns_schema_valid_json_on_a_long_prompt(models, tmp_path, request):
    """Real call through the router to gemma3:4b. The prompt is longer than Ollama's default context window, so a
    reported prompt size above 4096 tokens shows num_ctx reached Ollama (otherwise the input is silently cut)."""
    if "local_llm" not in (request.config.option.markexpr or ""):
        pytest.skip("live Ollama test; run with -m local_llm")
    if not _ollama_has("gemma3:4b"):
        pytest.skip("Ollama with gemma3:4b not available (ollama pull gemma3:4b)")
    filler = "\n".join(f"[f{i}] 2024-0{1 + i % 9}-1{i % 9} glucose {90 + i % 7} mg/dL (normal)" for i in range(450))
    req = _req(blocks=("CASE CARD:\n" + filler + "\n[f999] 2025-06-10 HbA1c 7.4 % (high)",
                       "LENS: none",
                       "Propose up to two actions. Echo the nonce exactly: draft_nonce = ab12cd34ef56"))
    llm = RealLLM(models, profile="local", mode="off", cache_dir=str(tmp_path / "c"))
    res = llm.call(req)
    print("\nINPUT  tail:", req.blocks[0][-60:], "|", req.blocks[2])
    print("OUTPUT:", json.dumps(res.data), "\nUSAGE:", res.usage, "MODEL:", res.model, f"{res.latency_ms:.0f} ms")
    assert res.data is not None, res.raw
    jsonschema.validate(res.data, SCHEMA)
    assert res.model == "ollama_chat/gemma3:4b"
    assert res.usage["input_tokens"] > 4096


# ------------------------------------------------------------------------------------------- entry points (PR-003)

@pytest.mark.unit
def test_demo_real_llm_builds_a_cache_key_with_the_registry_version(mem_ctx):
    """scripts/demo_part2.py --model real crashed on its first model call: it read
    `ctx.registry.registry_version()`, which does not exist (Registry.version is a property). The fake model never
    builds a cache key, so only a real run could find it (found by the first local-profile demo run)."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "scripts" / "demo_part2.py"
    spec = importlib.util.spec_from_file_location("demo_part2_under_test", path)
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    llm = demo.make_real_llm(mem_ctx, fixture_cfg())
    key = llm.request_key(_req())
    assert key["registry_version"] == mem_ctx.registry.version and isinstance(key["registry_version"], int)


@pytest.mark.unit
def test_gemini_profile_is_gemini_only_and_needs_its_key(models, monkeypatch, tmp_path):
    """The `gemini` profile has no Ollama fallback (nothing runs locally) and reports GEMINI_API_KEY when absent."""
    pytest.importorskip("litellm")
    prof = resolve_profile(models, "gemini", required_tiers=("cheap", "doctor", "adjudicator"))
    assert all(d.model.startswith("gemini/") for deps in prof.tiers.values() for d in deps)
    assert prof.num_retries >= 1                                     # free-tier 429s are retried, not fatal
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    llm = RealLLM(models, profile="gemini", cache_dir=str(tmp_path / "c"))
    assert "GEMINI_API_KEY" in llm.missing_credentials()               # LiteLLM also accepts GOOGLE_API_KEY
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert llm.missing_credentials() == []


@pytest.mark.unit
def test_backend_loads_dotenv_before_checking_keys(models, monkeypatch):
    """Keys kept only in .env must be seen: the backend loads settings (and so .env) when it is built."""
    from accum import config

    calls = []
    monkeypatch.setattr(config, "settings", lambda: calls.append(1) or {})
    LiteLLMBackend(resolve_profile(models, "gemini"))
    assert calls


@pytest.mark.unit
def test_colab_profile_uses_a_12b_model_at_ollama_api_base(models, monkeypatch, tmp_path):
    """PR-005: `colab` runs gemma4:12b (fallback gemma3:12b) wherever OLLAMA_API_BASE points; no key, nothing local."""
    monkeypatch.setenv("OLLAMA_API_BASE", "https://example.trycloudflare.com")
    prof = resolve_profile(models, "colab", required_tiers=("cheap", "doctor", "adjudicator"))
    for tier, deps in prof.tiers.items():
        assert [d.model for d in deps] == ["ollama_chat/gemma4:12b", "ollama_chat/gemma3:12b"], tier
    spec = router_spec(prof)
    assert {m["litellm_params"]["api_base"] for m in spec["model_list"]} == {"https://example.trycloudflare.com"}
    assert {"doctor#0": ["doctor#1"]} in spec["fallbacks"]
    assert RealLLM(models, profile="colab", cache_dir=str(tmp_path / "c")).missing_credentials() == []


@pytest.mark.unit
def test_provider_json_generation_failure_is_invalid_output_not_a_crash(models, tmp_path):
    """PR-007: Groq answers HTTP 400 "Failed to generate JSON" when the model's JSON fails its schema check. That
    crashed the first Groq eval; it must come back as invalid_json (the pipeline repairs or abstains), uncached.
    Any other 400 still raises."""
    class BadRequestError(Exception):
        pass

    groq_400 = BadRequestError('GroqException - {"error":{"message":"Failed to generate JSON. Please adjust your '
                               'prompt. See \'failed_generation\' for more details.","code":"json_validate_failed",'
                               '"failed_generation":"{\\"draft_nonce\\": \\"ab12\\""}}')
    router = FakeRouter(None, [groq_400])
    llm = RealLLM(models, profile="groq", router_factory=lambda spec: router, cache_dir=str(tmp_path / "c"))
    res = llm.call(_req())
    assert res.data is None and res.error == "invalid_json"
    assert "json_validate_failed" in res.raw and "failed_generation" in res.raw
    assert not list((tmp_path / "c").glob("*.json"))
    other = FakeRouter(None, [BadRequestError("context_length_exceeded: prompt is too long")])
    llm2 = RealLLM(models, profile="groq", router_factory=lambda spec: other, cache_dir=str(tmp_path / "c2"))
    with pytest.raises(BadRequestError):
        llm2.call(_req())


@pytest.mark.unit
def test_groq_failed_to_validate_json_wording_is_also_invalid_output(models, tmp_path):
    """The rerun of the Groq eval crashed on the other wording, whose str() carries no error code (the exact text
    litellm raised): "litellm.BadRequestError: GroqException - Failed to validate JSON. Please adjust your prompt.
    See 'failed_generation' for more details."""
    class BadRequestError(Exception):
        pass

    real = BadRequestError("litellm.BadRequestError: GroqException - Failed to validate JSON. Please adjust your "
                           "prompt. See 'failed_generation' for more details.  LiteLLM Retried: 3 times")
    router = FakeRouter(None, [real])
    llm = RealLLM(models, profile="groq", router_factory=lambda spec: router, cache_dir=str(tmp_path / "c"))
    res = llm.call(_req())
    assert res.data is None and res.error == "invalid_json" and "Failed to validate JSON" in res.raw
    # the code alone, only in the response body, is enough too
    body_only = BadRequestError("Bad Request")
    body_only.body = {"error": {"code": "json_validate_failed"}}
    llm2 = RealLLM(models, profile="groq", router_factory=lambda spec: FakeRouter(None, [body_only]),
                   cache_dir=str(tmp_path / "c2"))
    assert llm2.call(_req()).error == "invalid_json"


# ------------------------------------------------------------------------- effort in the cache key (PR-008)

@pytest.mark.unit
def test_effort_for_prefers_the_deployment_reasoning_effort(models):
    p = resolve_profile(models, "groq")
    assert p.effort_for("doctor") == "low"            # the deployment's own reasoning_effort
    assert p.effort_for("cheap") == "low"
    assert p.effort_for("adjudicator") == "medium"    # qwen sets none: the profile's effort map
    claude = resolve_profile(models, "claude")
    assert {t: claude.effort_for(t) for t in ("cheap", "doctor", "adjudicator")} == models["effort"]


@pytest.mark.unit
def test_changing_only_a_deployments_reasoning_effort_changes_the_cache_key(models, tmp_path):
    keys = {}
    for effort in ("low", "medium"):
        m = copy.deepcopy(models)
        m["profiles"]["groq"]["tiers"]["doctor"][0]["reasoning_effort"] = effort
        llm = RealLLM(m, profile="groq", router_factory=lambda spec: FakeRouter(spec, []), cache_dir=str(tmp_path))
        keys[effort] = llm.cache.key_for(llm.request_key(_req()))
        assert llm.request_key(_req())["effort"] == effort
    assert keys["low"] != keys["medium"]    # a medium answer is never replayed for a low call


@pytest.mark.unit
def test_groq_doctor_tier_is_low_effort_with_a_qwen_fallback(models):
    p = resolve_profile(models, "groq")
    assert [d.model for d in p.tiers["doctor"]] == ["groq/openai/gpt-oss-120b", "groq/qwen/qwen3.8-27b"]
    assert p.tiers["doctor"][0].params["reasoning_effort"] == "low"
    assert {"doctor#0": ["doctor#1"]} in router_spec(p)["fallbacks"]
