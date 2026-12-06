"""Record/replay cache for LLM calls, keyed by a hash of the full request.

Modes (config llm.cache_mode, or per call):
  record  read-through: return a cached response if present, otherwise call the API and store it
  replay  never touch the network; a miss raises CacheMiss
  off     always call the API (used by the stability test E7); responses are not stored
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from accum import config
from accum.ids import canonical_json, sha256_hex


class CacheMiss(RuntimeError):
    pass


class LLMUnavailable(RuntimeError):
    """No cached answer and no credentials to fetch one."""


class LLMRefused(RuntimeError):
    pass


def has_credentials() -> bool:
    config.settings()  # loads .env
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


class LLMCache:
    def __init__(self, directory: str | os.PathLike):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def key_for(request: dict[str, Any]) -> str:
        return sha256_hex(canonical_json(request))

    def _path(self, key: str) -> Path:
        return self.dir / f"{key}.json"

    def get(self, key: str) -> Any | None:
        p = self._path(key)
        if not p.exists():
            return None
        return json.loads(p.read_text())["response"]

    def put(self, key: str, request: dict[str, Any], response: Any) -> None:
        payload = {
            "request": request,
            "response": response,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        tmp = self._path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=1, ensure_ascii=False, sort_keys=True))
        tmp.replace(self._path(key))


def _default_client_factory():
    import anthropic

    return anthropic.Anthropic()


def part1_profile_cfg() -> dict:
    """config.yaml `llm:` in the shape accum.llm_router.resolve_profile reads (one tier, `default`)."""
    llm = config.get("llm") or {}
    return {"profile": llm.get("profile"), "tiers": {"default": llm.get("model")},
            "max_tokens": {"default": int(llm.get("max_tokens", 16000))}, "effort": {"default": llm.get("effort")},
            "cache_dir": llm.get("cache_dir", "var/llm_cache"), "profiles": llm.get("profiles") or {}}


class CachedLLM:
    """Structured-output LLM calls through the cache. The API client is created lazily, only on a miss.

    The model profile (`A2A_LLM_PROFILE`, else config.yaml `llm.profile`, else `claude`; see accum.llm_router)
    decides the backend: `claude` is the Anthropic call below, a `litellm` profile goes through the LiteLLM router.
    `router_factory` injects a fake router for tests."""

    def __init__(
        self,
        cache: LLMCache | None = None,
        client_factory: Callable[[], Any] | None = None,
        model: str | None = None,
        effort: str | None = None,
        mode: str | None = None,
        profile: str | None = None,
        router_factory: Callable[[dict], Any] | None = None,
    ):
        from accum.llm_router import LiteLLMBackend, resolve_profile

        self.profile = resolve_profile(part1_profile_cfg(), profile, required_tiers=("default",))
        self._backend = (LiteLLMBackend(self.profile, router_factory) if self.profile.backend == "litellm" else None)
        self._router_factory = router_factory
        cache_dir = self.profile.cache_dir or "var/llm_cache"
        self.cache = cache or LLMCache(config.resolve_path(cache_dir))
        self._client_factory = client_factory or _default_client_factory
        self._client = None
        self.model = model or self.profile.model_for("default")
        # a litellm deployment's own reasoning_effort is what the call runs at, so it is what the key records (PR-008)
        self.effort = (effort or (self.profile.effort_for("default") if self._backend is not None else None)
                       or config.get("llm.effort", "medium"))
        self.mode = mode or config.get("llm.cache_mode", "record")
        self.network_calls = 0

    def missing_credentials(self) -> list[str]:
        """What is still needed before a cache miss can be answered (empty list: ready)."""
        if self._backend is not None:
            return [] if self._router_factory is not None else self._backend.missing_credentials()
        if self._client_factory is not _default_client_factory or has_credentials():
            return []
        return ["ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN"]

    def _get_client(self):
        if self._client is None:
            self._client = self._client_factory()
        return self._client

    def request_for(self, *, system: str, user: str, schema: dict[str, Any], prompt_version: str | None = None,
                    registry_version: int | None = None) -> dict[str, Any]:
        """The cache key covers the model id, prompt version and registry version (Part 2 change R5)."""
        return {"model": self.model, "effort": self.effort, "prompt_version": prompt_version,
                "registry_version": registry_version, "system": system, "user": user, "schema": schema}

    def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], mode: str | None = None,
        prompt_version: str | None = None, registry_version: int | None = None,
    ) -> dict[str, Any]:
        mode = mode or self.mode
        request = self.request_for(system=system, user=user, schema=schema, prompt_version=prompt_version,
                                   registry_version=registry_version)
        key = self.cache.key_for(request)
        if mode != "off":
            hit = self.cache.get(key)
            if hit is not None:
                return hit
            if mode == "replay":
                raise CacheMiss(f"no cached LLM response for key {key[:12]}")
        missing = self.missing_credentials()
        if missing:
            raise LLMUnavailable(f"no cached response and profile {self.profile.name!r} is missing: "
                                 f"{', '.join(missing)}")
        data = self._call_litellm(system=system, user=user, schema=schema) if self._backend is not None \
            else self._call(system=system, user=user, schema=schema)
        if mode != "off":
            self.cache.put(key, request, data)
        return data

    def _call(self, *, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        client = self._get_client()
        self.network_calls += 1
        kwargs: dict[str, Any] = dict(
            model=self.model,
            max_tokens=int(config.get("llm.max_tokens", 16000)),
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
        )
        if config.get("llm.server_side_fallback", False):
            response = client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
            )
        else:
            response = client.messages.create(**kwargs)
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            raise LLMRefused(f"model refused: {getattr(details, 'category', None)}")
        if response.stop_reason == "max_tokens":
            raise RuntimeError("LLM output truncated at max_tokens; raise llm.max_tokens")
        text = next(b.text for b in response.content if b.type == "text")
        return json.loads(text)

    def _call_litellm(self, *, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        """Same contract as _call: a dict, or the same error types (RuntimeError on truncation, ValueError when the
        reply is not a JSON object)."""
        self.network_calls += 1
        data, _usage, raw, served, _reasoning = self._backend.complete_json(
            tier="default", system=system, user=user, schema=schema,
            max_tokens=int(self.profile.max_tokens.get("default", 16000)))
        if data is None and raw == "truncated at max_tokens":
            raise RuntimeError(f"LLM output truncated at max_tokens ({served}); raise the profile's max_tokens")
        if data is None:
            raise ValueError(f"LLM output from {served} is not a JSON object: {(raw or '')[:200]!r}")
        return data
