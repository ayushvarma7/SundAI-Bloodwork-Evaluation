"""The ONLY module that calls the Anthropic API."""
import asyncio
import hashlib
import json
import logging
from pathlib import Path
from typing import TypeVar

import anthropic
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
    for part in (settings.model, settings.fallback_model, schema.__name__,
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

    out, usage = await _call_api(system=system, context=context, instruction=instruction, schema=schema)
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
