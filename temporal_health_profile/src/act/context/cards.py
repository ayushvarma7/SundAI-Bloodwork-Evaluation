"""World-context card library: load, validate, lint (designdoc2 P2-3). Expiry is checked at selection time."""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

import jsonschema
import yaml


class CardError(ValueError):
    pass


def _iso(v) -> str:
    if isinstance(v, (date, datetime)):
        return v.isoformat()[:10]
    return str(v)


def lint_text(text: str, banned_terms: list[str], sensitive_terms: list[str], max_words: int) -> list[str]:
    problems = []
    n = len(text.split())
    if n > max_words:
        problems.append(f"text has {n} words (max {max_words})")
    for t in [*banned_terms, *sensitive_terms]:
        if t and re.search(rf"(?<![\w-]){re.escape(t)}(?![\w-])", text, flags=re.I):
            problems.append(f"text contains banned or sensitive term '{t}'")
    return problems


def load_cards(files: list[Path], cfg_dir: Path, *, banned_terms: list[str], sensitive_terms: list[str],
               max_words: int = 60) -> dict[str, dict]:
    from act.config_loader import ConfigError

    schema = json.loads((cfg_dir / "schemas" / "card.schema.json").read_text())
    out: dict[str, dict] = {}
    for p in files:
        data = yaml.safe_load(p.read_text())
        if not isinstance(data, dict):
            raise ConfigError(f"card {p.name}: not a mapping")
        data["valid_from"], data["expires_at"] = _iso(data.get("valid_from")), _iso(data.get("expires_at"))
        try:
            jsonschema.validate(data, schema)
        except jsonschema.ValidationError as ex:
            raise ConfigError(f"card {p.name}: {ex.message}") from None
        data["text"] = " ".join(str(data["text"]).split())
        probs = lint_text(data["text"], banned_terms, sensitive_terms, max_words)
        if probs:
            raise ConfigError(f"card {data['card_id']}: " + "; ".join(probs))
        key = f"{data['card_id']}@{data['version']}"
        if key in out:
            raise ConfigError(f"duplicate card {key}")
        data["key"] = key
        out[key] = data
    return out
