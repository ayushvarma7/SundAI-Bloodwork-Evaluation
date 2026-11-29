"""Configuration loading. Values come from config.yaml; secrets come from .env."""
from __future__ import annotations

import contextlib
import copy
import os
from pathlib import Path
from typing import Any, Iterator

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]

_settings: dict[str, Any] | None = None


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_settings(path: str | os.PathLike | None = None) -> dict[str, Any]:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    cfg_path = Path(path or os.environ.get("ACCUM_CONFIG") or PROJECT_ROOT / "config.yaml")
    with open(cfg_path) as f:
        data = yaml.safe_load(f) or {}
    if os.environ.get("FALKORDB_HOST"):
        data.setdefault("falkordb", {})["host"] = os.environ["FALKORDB_HOST"]
    if os.environ.get("FALKORDB_PORT"):
        data.setdefault("falkordb", {})["port"] = int(os.environ["FALKORDB_PORT"])
    return data


def settings() -> dict[str, Any]:
    global _settings
    if _settings is None:
        _settings = load_settings()
    return _settings


def get(dotted: str, default: Any = None) -> Any:
    node: Any = settings()
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def resolve_path(p: str | os.PathLike) -> Path:
    p = Path(p)
    return p if p.is_absolute() else PROJECT_ROOT / p


@contextlib.contextmanager
def override(**overrides: Any) -> Iterator[dict[str, Any]]:
    """Temporarily override settings. Keys may be dotted, e.g. override(**{"llm.cache_mode": "replay"})."""
    global _settings
    old = settings()
    new = copy.deepcopy(old)
    for dotted, value in overrides.items():
        node = new
        parts = dotted.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
    _settings = new
    try:
        yield new
    finally:
        _settings = old
