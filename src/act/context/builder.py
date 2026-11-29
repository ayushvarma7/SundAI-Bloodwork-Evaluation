"""Context builder: select the world cards that apply to this person at valid_at (designdoc2 P2-3)."""
from __future__ import annotations

from datetime import datetime

from act.context.matcher import evaluate


def is_valid(card: dict, at: datetime) -> bool:
    d = at.date().isoformat()
    return card["valid_from"] <= d <= card["expires_at"]


def select(cards: dict[str, dict], facts: list[dict], valid_at: datetime, *, concepts: dict | None = None,
           max_per_domain: int = 3, hard_refs: set[str] | None = None) -> list[str]:
    """Deterministic: per domain, most specific match (most leaves matched) first, then newest valid_from,
    then card_id. Expired or not-yet-valid cards are never selected. Hard cards only if a rule variable asks."""
    hard_refs = hard_refs or set()
    by_domain: dict[str, list[tuple]] = {}
    for key, c in cards.items():
        if c.get("status", "active") != "active" or not is_valid(c, valid_at):
            continue
        if c["type"] == "hard" and c["card_id"] not in hard_refs:
            continue
        ok, leaves = evaluate(c["applies_when"], facts, valid_at, concepts)
        if ok:
            by_domain.setdefault(c["domain"], []).append((-leaves, _neg_date(c["valid_from"]), c["card_id"], key))
    out: list[str] = []
    for domain in sorted(by_domain):
        out += [k for *_, k in sorted(by_domain[domain])[:max_per_domain]]
    return out


def _neg_date(iso: str) -> int:
    return -int(iso.replace("-", ""))
