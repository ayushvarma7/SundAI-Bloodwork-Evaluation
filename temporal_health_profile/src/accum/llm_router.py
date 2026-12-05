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
from dataclasses import dataclass, field
from typing import Any, Callable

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

    def model_for(self, tier: str) -> str:
        """The configured primary model id for a tier (what the cache key and the run record name)."""
        try:
            return self.tiers[tier][0].model
        except (KeyError, IndexError):
            raise ProfileError(f"profile {self.name!r} has no deployment for tier {tier!r}") from None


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
    )


# ---------------------------------------------------------------------------------------------- LiteLLM backend

def _is_ollama(model: str) -> bool:
    return model.split("/", 1)[0] in ("ollama", "ollama_chat")


def _litellm_params(d: Deployment) -> dict:
    p = {"model": d.model, **d.params}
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


SCHEMA_INSTRUCTION = ("\n\nRespond with one JSON object only, no prose and no code fence. It must validate "
                      "against this JSON schema:\n")


class LiteLLMBackend:
    """Calls a profile's tier through a LiteLLM Router. `router_factory` lets tests inject a fake router."""

    def __init__(self, profile: Profile, router_factory: Callable[[dict], Any] | None = None):
        if profile.backend != "litellm":
            raise ProfileError(f"LiteLLMBackend needs a litellm profile, got {profile.backend!r}")
        self.profile = profile
        self._factory = router_factory
        self._router = None
        self.network_calls = 0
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

    def supports_schema(self, model: str) -> bool:
        if _is_ollama(model):
            return True  # Ollama turns a JSON schema into grammar-constrained decoding
        try:
            import litellm
            return bool(litellm.supports_response_schema(model=model))
        except Exception:  # noqa: BLE001
            return False

    def complete_json(self, *, tier: str, system: str, user: str | list[str], schema: dict,
                      max_tokens: int | None = None) -> tuple[dict | None, dict, str | None, str]:
        """Returns (data or None, usage, raw text, model that answered)."""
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
        self.network_calls += 1
        router = self._get_router()
        try:
            resp = router.completion(**kwargs)
        except Exception as ex:  # noqa: BLE001
            if _unavailable(ex):
                from accum.llm_cache import LLMUnavailable

                raise LLMUnavailable(f"profile {self.profile.name!r} tier {tier!r}: every deployment failed "
                                     f"({type(ex).__name__}: {str(ex)[:200]})") from ex
            raise
        choice = resp.choices[0]
        raw = choice.message.content or ""
        hidden = getattr(resp, "_hidden_params", None) or {}
        served = hidden.get("litellm_model_name") or getattr(resp, "model", None) or primary
        usage = normalize_usage(getattr(resp, "usage", None) or {})
        if getattr(choice, "finish_reason", None) == "length":
            return None, usage, "truncated at max_tokens", served
        return parse_json(raw), usage, raw, served
