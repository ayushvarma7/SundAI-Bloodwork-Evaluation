"""Tiny JSON file store under settings.storage_dir."""
import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .config import settings


def path(*parts: str) -> Path:
    p = settings.storage_dir.joinpath(*parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _dump(obj: Any) -> Any:
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    if isinstance(obj, list):
        return [_dump(o) for o in obj]
    if isinstance(obj, dict):
        return {k: _dump(v) for k, v in obj.items()}
    return obj


def write_json(p: Path, obj: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(_dump(obj), indent=2, ensure_ascii=False, default=str))
    os.replace(tmp, p)


def read_json(p: Path) -> Any | None:
    if not p.exists():
        return None
    return json.loads(p.read_text())


def list_json(directory: Path) -> list[Any]:
    if not directory.exists():
        return []
    return [json.loads(f.read_text()) for f in sorted(directory.glob("*.json"))]


def new_id(prefix: str) -> str:
    return f"{prefix}_{datetime.now(timezone.utc):%Y%m%d_%H%M%S}_{secrets.token_hex(3)}"
