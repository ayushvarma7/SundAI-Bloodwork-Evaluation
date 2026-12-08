"""Which registry operations auto-approve and which go to review (or are rejected)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from accum import config

AUTO_OPS = {"ADD", "EXTEND", "DEPRECATE", "PROMOTE"}
REVIEW_OPS = {"SPLIT", "MERGE"}


@dataclass
class Decision:
    action: Literal["auto", "review", "reject"]
    reason: str


def blocklisted(*texts: str) -> str | None:
    patterns = config.get("registry.blocklist_patterns", []) or []
    blob = " ".join(t for t in texts if t).lower()
    for p in patterns:
        if re.search(p, blob):
            return p
    return None


def decide(op: str, *, name: str = "", description: str = "", near_duplicate: bool = False) -> Decision:
    hit = blocklisted(name, description)
    if hit:
        return Decision("reject", f"blocklisted: fields that encode demographic adjustments of clinical values ({hit})")
    if op in REVIEW_OPS:
        return Decision("review", f"{op} always needs review")
    if near_duplicate:
        return Decision("review", "near-duplicate of an existing concept")
    if op in AUTO_OPS:
        return Decision("auto", f"{op} auto-approves")
    return Decision("review", f"unknown op {op}")
