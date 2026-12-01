"""The ONLY module that calls an LLM API (Anthropic, or Gemini / Groq via their OpenAI-compatible endpoints)."""
import asyncio
import hashlib
import json
import logging
from pathlib import Path
from typing import TypeVar

import anthropic
import httpx
from pydantic import ValidationError
from pydantic import BaseModel

from . import storage
from .config import settings
from .models import Usage

log = logging.getLogger("llm")
T = TypeVar("T", bound=BaseModel)

_client: anthropic.AsyncAnthropic | None = None
_sems: dict[int, asyncio.Semaphore] = {}


class LLMError(Exception):
    pass


def _get_client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key,
                                           timeout=300.0, max_retries=4)
    return _client


def _semaphore() -> asyncio.Semaphore:
    # one semaphore per event loop (tests and the server may use different loops)
    loop_id = id(asyncio.get_running_loop())
    if loop_id not in _sems:
        _sems[loop_id] = asyncio.Semaphore(settings.max_concurrency)
    return _sems[loop_id]


def _usage(u, model: str) -> Usage:
    p_in, p_out, p_cr, p_cw = settings.prices.get(model, settings.prices["claude-opus-5-5"])
    cr = getattr(u, "cache_read_input_tokens", 0) or 0
    cw = getattr(u, "cache_creation_input_tokens", 0) or 0
    cost = (u.input_tokens * p_in + u.output_tokens * p_out + cr * p_cr + cw * p_cw) / 1_000_000
    return Usage(calls=1, input_tokens=u.input_tokens, output_tokens=u.output_tokens,
                 cache_read_input_tokens=cr, cache_creation_input_tokens=cw,
                 est_cost_usd=round(cost, 4))


def _cache_file(system: str, context: str, instruction: str, schema: type[BaseModel]) -> Path:
    """Disk cache key: identical prompt + output schema + model chain → identical answer."""
    h = hashlib.sha256()
    for part in (settings.provider, settings.model, settings.fallback_model, schema.__name__,
                 json.dumps(schema.model_json_schema(), sort_keys=True), system, context, instruction):
        h.update(part.encode())
        h.update(b"\x00")
    return storage.path("llm_cache", f"{h.hexdigest()}.json")


async def call_structured(*, system: str, context: str, instruction: str,
                          schema: type[T]) -> tuple[T, Usage]:
    """system: constant text. context: evidence pack + case (cached prefix).
    instruction: role-specific text placed AFTER the cache breakpoint.

    Real responses are cached on disk (storage/llm_cache/), so repeating an identical
    request costs no tokens. Set LLM_CACHE=false to always call the API."""
    if settings.mock_llm:
        from .mock_llm import mock_response
        return mock_response(schema, context, instruction), Usage()

    cache = _cache_file(system, context, instruction, schema) if settings.llm_cache else None
    if cache and cache.exists():
        try:
            out = schema.model_validate(storage.read_json(cache)["output"])
            log.info("llm cache hit %s (%s)", schema.__name__, cache.stem[:12])
            return out, Usage()
        except Exception as e:  # stale or corrupt entry: fall through to the API
            log.warning("ignoring bad llm cache entry %s: %s", cache.name, e)

    call = _call_api if settings.provider == "anthropic" else _call_openai_compat
    out, usage = await call(system=system, context=context, instruction=instruction, schema=schema)
    if cache:
        storage.write_json(cache, {"schema": schema.__name__, "output": out, "usage": usage})
    return out, usage


async def _call_api(*, system: str, context: str, instruction: str,
                    schema: type[T]) -> tuple[T, Usage]:

    messages = [{"role": "user", "content": [
        {"type": "text", "text": context, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": instruction},
    ]}]
    async with _semaphore():
        for model in (settings.model, settings.fallback_model):
            try:
                resp = await _get_client().messages.parse(
                    model=model,
                    max_tokens=settings.max_tokens,
                    system=system,
                    messages=messages,
                    output_format=schema,
                )
            except anthropic.AuthenticationError as e:
                raise LLMError("ANTHROPIC_API_KEY is invalid") from e
            except anthropic.BadRequestError as e:
                raise LLMError(f"Bad request: {e.message}") from e
            except anthropic.RateLimitError as e:
                raise LLMError("Rate limited by the API; try again shortly") from e
            except anthropic.APIStatusError as e:
                raise LLMError(f"API error {e.status_code}: {e.message}") from e
            except anthropic.APIConnectionError as e:
                raise LLMError("Network error reaching the Anthropic API") from e

            if resp.stop_reason == "refusal":
                log.warning("model %s refused; trying fallback", model)
                continue
            if resp.stop_reason == "max_tokens":
                raise LLMError("Output truncated (max_tokens reached)")
            if resp.parsed_output is None:
                raise LLMError("Model returned no structured output")
            u = _usage(resp.usage, model)
            log.info("llm %s %s in=%d out=%d cache_read=%d cache_write=%d $%.4f", model,
                     schema.__name__, u.input_tokens, u.output_tokens,
                     u.cache_read_input_tokens, u.cache_creation_input_tokens, u.est_cost_usd)
            return resp.parsed_output, u
    raise LLMError("The model declined this request")


# ---- Gemini / Groq (OpenAI-compatible chat completions) ----
_BASE_URL = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
}
_http: httpx.AsyncClient | None = None


class _Overloaded(LLMError):
    """The model is busy (5xx); the caller should move on to the fallback model."""


def _get_http() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0))
    return _http


def _schema_prompt(schema: type[BaseModel]) -> str:
    return ("Reply with ONE JSON object only (no markdown, no prose) that validates against this JSON Schema. "
            "Use exactly these field names and allowed enum values:\n"
            + json.dumps(schema.model_json_schema(), separators=(",", ":")))


def _parse_json(text: str) -> object:
    t = text.strip()
    if t.startswith("```"):  # tolerate ```json fences
        t = t.split("\n", 1)[1] if "\n" in t else t
        t = t.rsplit("```", 1)[0]
    start, end = t.find("{"), t.rfind("}")
    return json.loads(t[start:end + 1] if start >= 0 and end > start else t)


async def _post_chat(model: str, messages: list[dict]) -> dict:
    url = f"{_BASE_URL[settings.provider]}/chat/completions"
    body = {"model": model, "messages": messages, "max_tokens": settings.max_tokens,
            "temperature": 0.2, "response_format": {"type": "json_object"}}
    headers = {"Authorization": f"Bearer {settings.api_key}"}
    for attempt in range(4):
        try:
            r = await _get_http().post(url, json=body, headers=headers)
        except httpx.TimeoutException as e:
            raise _Overloaded(f"{settings.provider} model {model} timed out") from e
        except httpx.HTTPError as e:
            raise LLMError(f"Network error reaching the {settings.provider} API") from e
        if r.status_code == 429:  # free tiers rate-limit often: back off and retry
            await asyncio.sleep(min(30, 2 ** attempt * 3))
            continue
        if r.status_code >= 500:  # overloaded: one quick retry, then let the caller try the fallback model
            if attempt == 0:
                await asyncio.sleep(2)
                continue
            raise _Overloaded(f"{settings.provider} model {model} is overloaded ({r.status_code})")
        if r.status_code in (401, 403):
            raise LLMError(f"{settings.provider.upper()} API key is invalid or not allowed for model {model}")
        if r.status_code >= 400:
            raise LLMError(f"{settings.provider} API error {r.status_code}: {r.text[:300]}")
        return r.json()
    raise LLMError(f"Rate limited by the {settings.provider} API; try again shortly (free tiers allow few requests per minute)")


async def _call_openai_compat(*, system: str, context: str, instruction: str,
                              schema: type[T]) -> tuple[T, Usage]:
    """Same contract as _call_api. No native structured output here, so the JSON Schema goes in the
    prompt, the reply is validated with Pydantic, and a bad reply is retried once with the errors."""
    messages = [
        {"role": "system", "content": f"{system}\n\n{_schema_prompt(schema)}"},
        {"role": "user", "content": f"{context}\n\n{instruction}"},
    ]
    total = Usage()
    async with _semaphore():
        for model in (settings.model, settings.fallback_model):
            for attempt in range(2):
                try:
                    data = await _post_chat(model, messages)
                except _Overloaded as e:
                    log.warning("%s; trying fallback model", e)
                    break
                u = data.get("usage") or {}
                total = Usage(calls=total.calls + 1,
                              input_tokens=total.input_tokens + int(u.get("prompt_tokens") or 0),
                              output_tokens=total.output_tokens + int(u.get("completion_tokens") or 0),
                              cache_read_input_tokens=0, cache_creation_input_tokens=0, est_cost_usd=0.0)
                choice = (data.get("choices") or [{}])[0]
                text = (choice.get("message") or {}).get("content") or ""
                if choice.get("finish_reason") == "length":
                    raise LLMError("Output truncated (max_tokens reached)")
                try:
                    out = schema.model_validate(_parse_json(text))
                    log.info("llm %s/%s %s in=%d out=%d", settings.provider, model, schema.__name__,
                             total.input_tokens, total.output_tokens)
                    return out, total
                except (ValueError, ValidationError) as e:
                    log.warning("%s/%s returned invalid %s (attempt %d): %s", settings.provider, model,
                                schema.__name__, attempt + 1, str(e)[:200])
                    messages = messages[:2] + [
                        {"role": "assistant", "content": text[:4000]},
                        {"role": "user", "content": f"That JSON was invalid: {str(e)[:1500]}\nReturn the corrected JSON object only."},
                    ]
            messages = messages[:2]
    raise LLMError(f"{settings.provider} returned no valid {schema.__name__} after retries")
