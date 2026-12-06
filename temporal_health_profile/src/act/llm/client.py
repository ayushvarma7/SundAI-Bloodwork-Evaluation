"""LLM client for Part 2: real models through Part 1's record/replay cache (designdoc2 P2-7).

Which models answer is a *profile* (`config/models.yaml` `profiles:`, selected by `A2A_LLM_PROFILE`; see
`accum.llm_router`). The `claude` profile uses the native Anthropic SDK below; a `litellm` profile (free or local
models) goes through the LiteLLM router.

Every call is a fresh message list: one system prompt and one user message made of content blocks. The system
prompt and the first user block (the case card) carry cache_control breakpoints, so everything shared across
doctors is a cached prefix. Structured output uses output_config.format json_schema; responses are validated
again in code. The cache key covers model id, prompt version and registry version (R5).
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from accum import config as p1config
from accum.llm_cache import CacheMiss, LLMCache, LLMRefused, LLMUnavailable, has_credentials
from accum.llm_router import LiteLLMBackend, Profile, resolve_profile

TIERS = ("cheap", "doctor", "adjudicator")


@dataclass
class LLMRequest:
    role: str                    # doctor | reask | panel_adjudicator | critic | patch | quick_pass | final_adjudicator | rule_candidate
    tier: str                    # cheap | doctor | adjudicator
    system: str
    blocks: list[str]            # user content blocks, in order
    schema: dict                 # API schema (validated again in code)
    prompt_version: str
    meta: dict = field(default_factory=dict)   # doctor_id, nonce, pass_no, manifest (logged; used by the fake)
    cache_breakpoints: tuple[int, ...] = (0,)  # user blocks that end a cacheable prefix

    def text(self) -> str:
        return self.system + "\n\n" + "\n\n".join(self.blocks)


@dataclass
class LLMResult:
    data: dict | None
    model: str
    usage: dict
    cache_hit: bool = False
    latency_ms: float = 0.0
    error: str | None = None
    raw: str | None = None
    reasoning: str | None = None   # the model's reasoning, when the provider returns it (VibeCoded PR-009)


class LLMClient(Protocol):
    def call(self, req: LLMRequest) -> LLMResult: ...


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class RealLLM:
    """Real models behind Part 1's record/replay cache. Model ids come from config/models.yaml (the active profile).

    `client_factory` injects an Anthropic-shaped client (claude profile); `router_factory` injects a LiteLLM-shaped
    router (litellm profiles). Either one skips the credentials check, for tests."""

    def __init__(self, models_cfg: dict, registry_version: Callable[[], int] | int = 0, mode: str | None = None,
                 client_factory: Callable[[], Any] | None = None, cache_dir: str | None = None,
                 profile: str | None = None, router_factory: Callable[[dict], Any] | None = None):
        self.models = models_cfg
        self.profile: Profile = resolve_profile(models_cfg, profile, required_tiers=TIERS)
        self.registry_version = registry_version
        self.mode = mode or models_cfg.get("cache_mode", "record")
        self.cache = LLMCache(p1config.resolve_path(cache_dir or self.profile.cache_dir
                                                    or "tests/fixtures/llm_cache/part2"))
        self._factory = client_factory
        self._router_factory = router_factory
        self._client = None
        self._backend = LiteLLMBackend(self.profile, router_factory) if self.profile.backend == "litellm" else None
        self.network_calls = 0

    def model_for(self, tier: str) -> str:
        return self.profile.model_for(tier)

    def missing_credentials(self) -> list[str]:
        """What is still needed before a cache miss can be answered (empty list: ready)."""
        if self._backend is not None:
            return [] if self._router_factory is not None else self._backend.missing_credentials()
        if self._factory is not None or has_credentials():
            return []
        return ["ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN"]

    def available(self) -> bool:
        return not self.missing_credentials()

    def request_key(self, req: LLMRequest) -> dict:
        rv = self.registry_version() if callable(self.registry_version) else self.registry_version
        return {"model": self.model_for(req.tier), "effort": self.profile.effort_for(req.tier),
                "prompt_version": req.prompt_version, "registry_version": rv, "system": req.system,
                "blocks": req.blocks, "schema": req.schema}

    def call(self, req: LLMRequest) -> LLMResult:
        model = self.model_for(req.tier)
        key_req = self.request_key(req)
        key = self.cache.key_for(key_req)
        t0 = time.perf_counter()
        if self.mode != "off":
            hit = self.cache.get(key)
            if hit is not None:
                return LLMResult(hit["data"], hit.get("served_model", model), hit["usage"], cache_hit=True,
                                 latency_ms=(time.perf_counter() - t0) * 1000, reasoning=hit.get("reasoning"))
            if self.mode == "replay":
                raise CacheMiss(f"no cached Part 2 LLM response for {req.role} (key {key[:12]})")
        missing = self.missing_credentials()
        if missing:
            raise LLMUnavailable(f"no cached response and profile {self.profile.name!r} is missing: "
                                 f"{', '.join(missing)}")
        if self._backend is not None:
            self.network_calls += 1
            data, usage, raw, served, reasoning = self._backend.complete_json(
                tier=req.tier, system=req.system, user=req.blocks, schema=req.schema,
                max_tokens=int(self.profile.max_tokens.get(req.tier, 6000)))
            # role, doctor_id and reasoning are for reading the log (scripts/show_reasoning.py), not part of the key
            payload = {"data": data, "usage": usage, "served_model": served, "reasoning": reasoning,
                       "role": req.role, "doctor_id": req.meta.get("doctor_id")}
        else:
            data, usage, raw = self._call(req, model)
            served, payload, reasoning = model, {"data": data, "usage": usage}, None
        if self.mode != "off" and data is not None:
            self.cache.put(key, key_req, payload)
        return LLMResult(data, served, usage, latency_ms=(time.perf_counter() - t0) * 1000,
                         error=None if data is not None else "invalid_json", raw=raw, reasoning=reasoning)

    def _get_client(self):
        if self._client is None:
            if self._factory is not None:
                self._client = self._factory()
            else:
                import anthropic

                self._client = anthropic.Anthropic()
        return self._client

    def _call(self, req: LLMRequest, model: str) -> tuple[dict | None, dict, str | None]:
        client = self._get_client()
        self.network_calls += 1
        content = []
        for i, b in enumerate(req.blocks):
            blk: dict[str, Any] = {"type": "text", "text": b}
            if i in req.cache_breakpoints:
                blk["cache_control"] = {"type": "ephemeral"}
            content.append(blk)
        effort = self.models.get("effort", {}).get(req.tier, "medium")
        response = client.messages.create(
            model=model,
            max_tokens=int(self.models.get("max_tokens", {}).get(req.tier, 6000)),
            system=[{"type": "text", "text": req.system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": content}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": req.schema}},
        )
        if response.stop_reason == "refusal":
            raise LLMRefused(f"model refused ({req.role})")
        u = response.usage
        usage = {"input_tokens": getattr(u, "input_tokens", 0) or 0, "output_tokens": getattr(u, "output_tokens", 0) or 0,
                 "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
                 "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0}
        if response.stop_reason == "max_tokens":
            return None, usage, "truncated at max_tokens"
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            return json.loads(text), usage, text
        except json.JSONDecodeError:
            return None, usage, text
