"""LLM client for Part 2: the real Anthropic client through Part 1's record/replay cache (designdoc2 P2-7).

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


class LLMClient(Protocol):
    def call(self, req: LLMRequest) -> LLMResult: ...


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class RealLLM:
    """Anthropic Messages API behind Part 1's record/replay cache. Model ids come from config/models.yaml."""

    def __init__(self, models_cfg: dict, registry_version: Callable[[], int] | int = 0, mode: str | None = None,
                 client_factory: Callable[[], Any] | None = None, cache_dir: str | None = None):
        self.models = models_cfg
        self.registry_version = registry_version
        self.mode = mode or models_cfg.get("cache_mode", "record")
        self.cache = LLMCache(p1config.resolve_path(cache_dir or models_cfg.get("cache_dir", "tests/fixtures/llm_cache/part2")))
        self._factory = client_factory
        self._client = None
        self.network_calls = 0

    def model_for(self, tier: str) -> str:
        return self.models["tiers"][tier]

    def request_key(self, req: LLMRequest) -> dict:
        rv = self.registry_version() if callable(self.registry_version) else self.registry_version
        return {"model": self.model_for(req.tier), "effort": self.models.get("effort", {}).get(req.tier),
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
                return LLMResult(hit["data"], model, hit["usage"], cache_hit=True,
                                 latency_ms=(time.perf_counter() - t0) * 1000)
            if self.mode == "replay":
                raise CacheMiss(f"no cached Part 2 LLM response for {req.role} (key {key[:12]})")
        if self._factory is None and not has_credentials():
            raise LLMUnavailable("no cached response and no ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN set")
        data, usage, raw = self._call(req, model)
        if self.mode != "off" and data is not None:
            self.cache.put(key, key_req, {"data": data, "usage": usage})
        return LLMResult(data, model, usage, latency_ms=(time.perf_counter() - t0) * 1000,
                         error=None if data is not None else "invalid_json", raw=raw)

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
