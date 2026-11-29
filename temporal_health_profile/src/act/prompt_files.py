"""Versioned prompt templates in config/prompts/*.md. The version header goes into the cache key and the run
record (Q8)."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from act.config_loader import CONFIG_DIR


@lru_cache(maxsize=64)
def load(name: str, cfg_dir: str | None = None) -> tuple[str, str]:
    p = Path(cfg_dir or CONFIG_DIR) / "prompts" / f"{name}.md"
    text = p.read_text()
    m = re.match(r"<!--\s*prompt_version:\s*(\S+)\s*-->\s*\n", text)
    if not m:
        raise ValueError(f"prompt {name} has no version header")
    return m.group(1), text[m.end():].strip()
