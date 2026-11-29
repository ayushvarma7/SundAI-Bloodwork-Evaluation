"""Normalize rule and panel items into match keys (designdoc2 P2-11)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CItem:
    uid: str
    side: str                      # rule | panel (used only for the label)
    keys: set[tuple[str, str]]     # (family, target); target may be "*"
    priority: str | None
    retest_days: int | None
    ref: object                    # FiredRule or panel item dict
    families: set[str] = field(default_factory=set)


def rule_item(cfg, fr) -> CItem:
    r = fr.rule
    targets = [cfg.normalize_target(t) for t in (r.get("tests") or ["*"])] or ["*"]
    keys = {(cfg.family(at), t) for at in r["action_types"] for t in targets}
    return CItem(uid=f"rule:{r['rule_id']}", side="rule", keys=keys, priority=r.get("priority"),
                 retest_days=r.get("retest_days"), ref=fr, families={k[0] for k in keys})


def panel_item(cfg, it: dict) -> CItem:
    fam = cfg.family(it["action_type"])
    t = cfg.normalize_target(it.get("target"))
    return CItem(uid=f"panel:{it['item_id']}", side="panel", keys={(fam, t)}, priority=it.get("priority"),
                 retest_days=it.get("retest_days"), ref=it, families={fam})
