"""Model router: one switchable *profile* decides which models answer each tier.

A profile is configuration (Part 2: `config/models.yaml` `profiles:`; Part 1: `config.yaml` `llm.profiles:`) and is
selected by the `A2A_LLM_PROFILE` environment variable, else the config's `profile:` key, else `claude`.

* backend `anthropic`: the native Anthropic SDK path in the caller (unchanged; keeps effort, prompt caching and
  structured outputs). This module only resolves its model ids.
* backend `litellm`: free or local models through a LiteLLM `Router`. Each tier lists deployments in order; the
  router falls back down the list when a call fails (free-tier rate limits, an outage).

Model ids live in configuration only. `litellm` is an optional dependency (extra `router`), imported lazily.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, NamedTuple

PROFILE_ENV = "A2A_LLM_PROFILE"
DEFAULT_PROFILE = "claude"
BACKENDS = ("anthropic", "litellm")
OLLAMA_DEFAULT_BASE = "http://localhost:11434"


class ProfileError(ValueError):
    """The selected profile is missing or malformed."""


@dataclass(frozen=True)
class Deployment:
    model: str                                   # LiteLLM model string, e.g. ollama_chat/gemma3:4b, groq/<id>
    params: dict = field(default_factory=dict)   # extra litellm_params (api_base, api_key, ...)


@dataclass
class Profile:
    name: str
    backend: str
    tiers: dict[str, list[Deployment]]
    max_tokens: dict[str, int] = field(default_factory=dict)
    effort: dict[str, str] = field(default_factory=dict)
    cache_dir: str | None = None
    timeout: float = 600.0
    num_retries: int = 1
    max_concurrency: int | None = None   # calls in flight at once for this profile (None: no cap)
    rpm: int | None = None               # default requests/min per model (a deployment may override)
    tpm: int | None = None               # default tokens/min per model (a deployment may override)

    def model_for(self, tier: str) -> str:
        """The configured primary model id for a tier (what the cache key and the run record name)."""
        try:
            return self.tiers[tier][0].model
        except (KeyError, IndexError):
            raise ProfileError(f"profile {self.name!r} has no deployment for tier {tier!r}") from None

    def effort_for(self, tier: str) -> str | None:
        """The reasoning effort a call on this tier runs at, for the cache key (VibeCoded PR-008): the primary
        deployment's own `reasoning_effort` when it sets one, else the profile's `effort` map. Claude deployments are
        plain model ids, so for them this is exactly `effort.get(tier)`."""
        deps = self.tiers.get(tier) or []
        if deps and deps[0].params.get("reasoning_effort") is not None:
            return deps[0].params["reasoning_effort"]
        return self.effort.get(tier)


def selected_name(cfg: dict, override: str | None = None) -> str:
    return override or os.environ.get(PROFILE_ENV) or cfg.get("profile") or DEFAULT_PROFILE


def _deployments(name: str, tier: str, spec: Any) -> list[Deployment]:
    items = spec if isinstance(spec, list) else [spec]
    out = []
    for it in items:
        if isinstance(it, str):
            out.append(Deployment(it))
        elif isinstance(it, dict) and isinstance(it.get("model"), str):
            out.append(Deployment(it["model"], {k: v for k, v in it.items() if k != "model"}))
        else:
            raise ProfileError(f"profile {name!r} tier {tier!r}: deployment must be a model string or "
                               f"{{model: ..., <litellm params>}}, got {it!r}")
    if not out:
        raise ProfileError(f"profile {name!r} tier {tier!r}: no deployments")
    return out


def resolve_profile(cfg: dict, override: str | None = None, *, required_tiers: tuple[str, ...] = ()) -> Profile:
    """Builds the active profile from a config block that has top-level `tiers` (the claude profile's ids) and an
    optional `profiles:` map. Top-level `max_tokens`, `effort`, `cache_dir` are defaults a profile may override."""
    name = selected_name(cfg, override)
    profiles = cfg.get("profiles") or {}
    if name == DEFAULT_PROFILE and name not in profiles:
        spec: dict = {"backend": "anthropic"}
    elif name in profiles:
        spec = profiles[name] or {}
    else:
        raise ProfileError(f"unknown model profile {name!r} (set by {PROFILE_ENV} or `profile:`); "
                           f"known: {', '.join(sorted(set(profiles) | {DEFAULT_PROFILE}))}")
    backend = spec.get("backend", "anthropic")
    if backend not in BACKENDS:
        raise ProfileError(f"profile {name!r}: backend must be one of {BACKENDS}, got {backend!r}")
    raw_tiers = spec.get("tiers") or (cfg.get("tiers") if backend == "anthropic" else None) or {}
    tiers = {t: _deployments(name, t, s) for t, s in raw_tiers.items()}
    missing = [t for t in required_tiers if t not in tiers]
    if missing:
        raise ProfileError(f"profile {name!r} is missing tiers: {', '.join(missing)}")
    return Profile(
        name=name, backend=backend, tiers=tiers,
        max_tokens={**(cfg.get("max_tokens") or {}), **(spec.get("max_tokens") or {})},
        effort={**(cfg.get("effort") or {}), **(spec.get("effort") or {})},
        cache_dir=spec.get("cache_dir") or cfg.get("cache_dir"),
        timeout=float(spec.get("timeout", cfg.get("timeout", 600))),
        num_retries=int(spec.get("num_retries", 1)),
        max_concurrency=(int(spec["max_concurrency"]) if spec.get("max_concurrency") else None),
        rpm=(int(spec["rpm"]) if spec.get("rpm") else None),
        tpm=(int(spec["tpm"]) if spec.get("tpm") else None),
    )


# ---------------------------------------------------------------------------------------------- LiteLLM backend

def _is_ollama(model: str) -> bool:
    return model.split("/", 1)[0] in ("ollama", "ollama_chat")


PACING_KEYS = ("rpm", "tpm")   # ours (the Pacer below), never passed to LiteLLM


def _litellm_params(d: Deployment) -> dict:
    p = {"model": d.model, **{k: v for k, v in d.params.items() if k not in PACING_KEYS}}
    if _is_ollama(d.model):
        p.setdefault("api_base", os.environ.get("OLLAMA_API_BASE", OLLAMA_DEFAULT_BASE))
    if "api_key_env" in p:  # read the key at call time from the named env var; never stored in config
        p["api_key"] = os.environ.get(p.pop("api_key_env"), "")
    return p


def router_spec(profile: Profile) -> dict:
    """The LiteLLM Router arguments: one model group per (tier, position), plus ordered fallbacks per tier."""
    model_list, fallbacks = [], []
    for tier, deps in profile.tiers.items():
        names = [f"{tier}#{i}" for i in range(len(deps))]
        for n, d in zip(names, deps):
            model_list.append({"model_name": n, "litellm_params": _litellm_params(d)})
        if len(names) > 1:
            fallbacks.append({names[0]: names[1:]})
    return {"model_list": model_list, "fallbacks": fallbacks, "num_retries": profile.num_retries,
            "timeout": profile.timeout}


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)


def parse_json(text: str) -> dict | None:
    """Strict JSON first; then without a ```json fence; then the outermost {...} span. None if nothing parses."""
    if not text:
        return None
    for candidate in (text, (_FENCE.match(text) or [None, None])[1]):
        if candidate:
            try:
                out = json.loads(candidate)
                return out if isinstance(out, dict) else None
            except json.JSONDecodeError:
                pass
    i, j = text.find("{"), text.rfind("}")
    if 0 <= i < j:
        try:
            out = json.loads(text[i:j + 1])
            return out if isinstance(out, dict) else None
        except json.JSONDecodeError:
            return None
    return None


class Completion(NamedTuple):
    """What LiteLLMBackend.complete_json returns. `reasoning` is the model's own reasoning text when the provider
    returns it (Groq gpt-oss: `message.reasoning`), else None (VibeCoded PR-009). It is logged, never prompted."""
    data: dict | None
    usage: dict
    raw: str | None
    served: str
    reasoning: str | None = None


def reasoning_text(message: Any) -> str | None:
    """The reasoning a provider returned with a message: LiteLLM's `reasoning_content`, else the provider's
    `reasoning` field, else the text of `thinking_blocks`."""
    for attr in ("reasoning_content", "reasoning"):
        v = getattr(message, attr, None)
        if isinstance(v, str) and v.strip():
            return v
    blocks = getattr(message, "thinking_blocks", None) or []
    text = "\n\n".join(b.get("thinking", "") if isinstance(b, dict) else str(getattr(b, "thinking", "") or "")
                        for b in blocks).strip()
    return text or None


def normalize_usage(u: Any) -> dict:
    """OpenAI-style usage -> the Anthropic-style keys the budget and run store read."""
    def g(obj, k):
        return (obj.get(k) if isinstance(obj, dict) else getattr(obj, k, None)) or 0
    details = (u.get("prompt_tokens_details") if isinstance(u, dict) else getattr(u, "prompt_tokens_details", None))
    return {"input_tokens": int(g(u, "prompt_tokens")), "output_tokens": int(g(u, "completion_tokens")),
            "cache_read_input_tokens": int(g(details, "cached_tokens")) if details else 0,
            "cache_creation_input_tokens": 0}


_UNAVAILABLE = ("APIConnectionError", "ServiceUnavailableError", "Timeout", "RateLimitError")


def _unavailable(ex: Exception) -> bool:
    """Connection, timeout, rate-limit and service errors mean 'no answer available', like a missing key."""
    return any(c.__name__ in _UNAVAILABLE for c in type(ex).__mro__)


_JSON_GENERATION_FAILED = re.compile(r"failed to (generate|validate) json|json_validate_failed")


def _json_generation_failed(ex: Exception) -> bool:
    """A provider that validates structured output server-side (Groq) answers HTTP 400 when the model's JSON does not
    match the schema ("Failed to generate JSON" / "Failed to validate JSON", code json_validate_failed). That is an
    invalid model output, the same as unparseable JSON, not a programming error. The code is only in the response
    body, so the body and message attributes are checked as well as str(ex)."""
    if not any(c.__name__ == "BadRequestError" for c in type(ex).__mro__):
        return False
    text = " ".join(str(x) for x in (ex, getattr(ex, "message", ""), getattr(ex, "body", ""),
                                      getattr(getattr(ex, "response", None), "text", "")) if x)
    return bool(_JSON_GENERATION_FAILED.search(text.lower()))


SCHEMA_INSTRUCTION = ("\n\nRespond with one JSON object only, no prose and no code fence. It must validate "
                      "against this JSON schema:\n")


# ---------------------------------------------------------------------------------------------- pacing

class Pacer:
    """Sliding-window limiter for one model: at most `rpm` requests and `tpm` tokens in any `window` seconds.

    A call reserves its estimated prompt tokens before it goes out (so concurrent callers see it) and settles the
    actual tokens when it returns. A single request larger than `tpm` still runs, once the window is empty.
    Thread-safe; `clock` and `sleep` are injectable for tests."""

    def __init__(self, rpm: int | None, tpm: int | None, *, window: float = 60.0,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.rpm, self.tpm, self.window = rpm, tpm, window
        self.clock, self.sleep = clock, sleep
        self.events: deque[list] = deque()   # [t, tokens]
        self.lock = threading.Lock()
        self.waited = 0.0

    def _trim(self, now: float) -> None:
        while self.events and now - self.events[0][0] >= self.window:
            self.events.popleft()

    def reserve(self, est_tokens: int) -> list:
        while True:
            with self.lock:
                now = self.clock()
                self._trim(now)
                used = sum(e[1] for e in self.events)
                over_r = bool(self.rpm) and len(self.events) >= self.rpm
                over_t = bool(self.tpm) and bool(self.events) and used + est_tokens > self.tpm
                if not (over_r or over_t):
                    entry = [now, est_tokens]
                    self.events.append(entry)
                    return entry
                wait = self.window - (now - self.events[0][0]) + 0.01
            self.waited += wait
            self.sleep(wait)

    def settle(self, entry: list, actual_tokens: int | None) -> None:
        if actual_tokens:
            with self.lock:
                entry[1] = int(actual_tokens)


_PACE_LOCK = threading.Lock()
_PACERS: dict[tuple[str, str], Pacer] = {}
_SEMAPHORES: dict[str, threading.BoundedSemaphore] = {}


def _shared_pacer(profile: str, model: str, rpm, tpm) -> Pacer:
    with _PACE_LOCK:
        return _PACERS.setdefault((profile, model), Pacer(rpm, tpm))


def _shared_semaphore(profile: str, n: int) -> threading.BoundedSemaphore:
    with _PACE_LOCK:
        return _SEMAPHORES.setdefault(profile, threading.BoundedSemaphore(n))


class LiteLLMBackend:
    """Calls a profile's tier through a LiteLLM Router. `router_factory` lets tests inject a fake router."""

    def __init__(self, profile: Profile, router_factory: Callable[[dict], Any] | None = None, *,
                 clock: Callable[[], float] | None = None, sleep: Callable[[float], None] | None = None):
        if profile.backend != "litellm":
            raise ProfileError(f"LiteLLMBackend needs a litellm profile, got {profile.backend!r}")
        self.profile = profile
        self._factory = router_factory
        self._router = None
        self.network_calls = 0
        # pacing is shared by every client of this profile in the process, unless a test injects a clock
        self._private = clock is not None or sleep is not None
        self._clock, self._sleep = clock or time.monotonic, sleep or time.sleep
        self._pacers: dict[str, Pacer] = {}
        n = profile.max_concurrency
        self._sem = (threading.BoundedSemaphore(n) if self._private else _shared_semaphore(profile.name, n)) if n else None
        from accum import config

        config.settings()  # loads .env, so provider keys kept there (GEMINI_API_KEY, ...) are seen

    def _get_router(self):
        if self._router is None:
            spec = router_spec(self.profile)
            if self._factory is not None:
                self._router = self._factory(spec)
            else:
                try:
                    import litellm
                    from litellm import Router
                except ImportError as ex:  # pragma: no cover - depends on the environment
                    raise ProfileError("profile uses backend litellm but litellm is not installed: "
                                       "uv pip install -e '.[router]'") from ex
                litellm.suppress_debug_info = True
                self._router = Router(**spec)
        return self._router

    def missing_credentials(self, tier: str | None = None) -> list[str]:
        """Env vars still needed before the *primary* deployment of each tier can answer. Fallbacks are best
        effort and do not count. Ollama needs no key (its base URL has a default)."""
        try:
            import litellm
        except ImportError:
            return ["litellm (pip extra 'router')"]
        out: list[str] = []
        tiers = [tier] if tier else list(self.profile.tiers)
        for t in tiers:
            d = self.profile.tiers[t][0]
            if _is_ollama(d.model):
                continue
            if "api_key_env" in d.params:
                if not os.environ.get(d.params["api_key_env"]):
                    out.append(d.params["api_key_env"])
                continue
            try:
                info = litellm.validate_environment(d.model)
            except Exception:  # noqa: BLE001 - unknown provider: let the call itself fail with a clear error
                continue
            out += [k for k in info.get("missing_keys", []) if not k.endswith("_API_BASE")]
        return sorted(set(out))

    def pacer_for(self, tier: str) -> Pacer | None:
        """The limiter for a tier's primary model: the deployment's rpm/tpm, else the profile's. None if unlimited."""
        d = self.profile.tiers[tier][0]
        rpm, tpm = d.params.get("rpm", self.profile.rpm), d.params.get("tpm", self.profile.tpm)
        if not rpm and not tpm:
            return None
        if d.model not in self._pacers:
            self._pacers[d.model] = (Pacer(rpm, tpm, clock=self._clock, sleep=self._sleep) if self._private
                                     else _shared_pacer(self.profile.name, d.model, rpm, tpm))
        return self._pacers[d.model]

    @property
    def paced_seconds(self) -> float:
        return sum(p.waited for p in self._pacers.values())

    def supports_schema(self, model: str) -> bool:
        if _is_ollama(model):
            return True  # Ollama turns a JSON schema into grammar-constrained decoding
        try:
            import litellm
            return bool(litellm.supports_response_schema(model=model))
        except Exception:  # noqa: BLE001
            return False

    def complete_json(self, *, tier: str, system: str, user: str | list[str], schema: dict,
                      max_tokens: int | None = None) -> Completion:
        """Returns a Completion: data or None, usage, raw text, the model that answered, its reasoning (or None)."""
        primary = self.profile.model_for(tier)
        text_user = user if isinstance(user, str) else "\n\n".join(user)
        native_schema = self.supports_schema(primary)
        sys_text = system if native_schema else system + SCHEMA_INSTRUCTION + json.dumps(schema, sort_keys=True)
        kwargs: dict[str, Any] = {
            "model": f"{tier}#0",
            "messages": [{"role": "system", "content": sys_text}, {"role": "user", "content": text_user}],
            "max_tokens": int(max_tokens or self.profile.max_tokens.get(tier, 4000)),
            "drop_params": True,
        }
        if native_schema:
            kwargs["response_format"] = {"type": "json_schema",
                                         "json_schema": {"name": "output", "schema": schema, "strict": False}}
        else:
            kwargs["response_format"] = {"type": "json_object"}
        router = self._get_router()
        pacer = self.pacer_for(tier)
        est = (len(sys_text) + len(text_user)) // 4
        if self._sem is not None:
            self._sem.acquire()
        try:
            entry = pacer.reserve(est) if pacer else None
            self.network_calls += 1
            try:
                resp = router.completion(**kwargs)
            except Exception as ex:  # noqa: BLE001
                if _json_generation_failed(ex):
                    # same contract as invalid JSON: no data, the provider's message (with failed_generation) as raw
                    return Completion(None, normalize_usage({}), f"provider rejected the JSON: {str(ex)[:2000]}",
                                      primary)
                if _unavailable(ex):
                    from accum.llm_cache import LLMUnavailable

                    raise LLMUnavailable(f"profile {self.profile.name!r} tier {tier!r}: every deployment failed "
                                         f"({type(ex).__name__}: {str(ex)[:200]})") from ex
                raise
            if pacer:
                u = getattr(resp, "usage", None)
                pacer.settle(entry, (normalize_usage(u)["input_tokens"] + normalize_usage(u)["output_tokens"])
                             if u else None)
        finally:
            if self._sem is not None:
                self._sem.release()
        choice = resp.choices[0]
        raw = choice.message.content or ""
        hidden = getattr(resp, "_hidden_params", None) or {}
        served = hidden.get("litellm_model_name") or getattr(resp, "model", None) or primary
        usage = normalize_usage(getattr(resp, "usage", None) or {})
        reasoning = reasoning_text(choice.message)
        if getattr(choice, "finish_reason", None) == "length":
            return Completion(None, usage, "truncated at max_tokens", served, reasoning)
        return Completion(parse_json(raw), usage, raw, served, reasoning)
