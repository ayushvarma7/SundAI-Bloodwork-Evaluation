"""Conflict classification inside an entry (designdoc2 P2-11). Policy symmetry: no rule here reads an item's
source except to set the label and to pair items across the two sides."""
from __future__ import annotations

import hashlib

from act.consolidate.normalize import CItem
from act.contracts import PlanEntry


def entry_id(members: list[CItem]) -> str:
    return "e-" + hashlib.sha256("|".join(sorted(m.uid for m in members)).encode()).hexdigest()[:10]


def conflicts(cfg, members: list[CItem]) -> list[dict]:
    t_tol = int(cfg.consolidation.get("timing_tolerance_steps", 0))
    p_tol = int(cfg.consolidation.get("priority_tolerance_levels", 0))
    out = []
    a_side = [m for m in members if m.side == "rule"]
    b_side = [m for m in members if m.side == "panel"]
    for a in a_side:
        for b in b_side:
            base = {"a": a.uid, "b": b.uid}
            for fa in a.families:
                for fb in b.families:
                    if frozenset((fa, fb)) in cfg.incompatible:
                        out.append({**base, "type": "incompatible", "detail": f"{fa} vs {fb}"})
            shared = a.families & b.families
            if shared and a.retest_days is not None and b.retest_days is not None:
                ia, ib = cfg.retest_index(a.retest_days), cfg.retest_index(b.retest_days)
                far = (abs(ia - ib) > t_tol) if ia is not None and ib is not None else a.retest_days != b.retest_days
                if far:
                    out.append({**base, "type": "timing", "detail": f"{a.retest_days} d vs {b.retest_days} d"})
            if abs(cfg.priority_rank(a.priority) - cfg.priority_rank(b.priority)) > p_tol:
                out.append({**base, "type": "priority", "detail": f"{a.priority} vs {b.priority}"})
    seen, uniq = set(), []
    for c in out:
        k = (c["a"], c["b"], c["type"])
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def build_entry(cfg, members: list[CItem]) -> PlanEntry:
    eid = entry_id(members)
    cs = conflicts(cfg, members)
    for c in cs:
        c["conflict_id"] = f"{eid}:{c['type']}:{c['a']}:{c['b']}"
    sides = {m.side for m in members}
    if cs:
        label = "tracks_disagree"
    elif sides == {"rule", "panel"}:
        label = "guideline+panel"
    else:
        label = "guideline" if "rule" in sides else "panel"
    pr = min((m.priority for m in members if m.priority), key=cfg.priority_rank, default="routine")
    flags: list[str] = []
    return PlanEntry(entry_id=eid, label=label, rule_items=[m.ref for m in members if m.side == "rule"],
                     panel_items=[m.ref for m in members if m.side == "panel"], conflicts=cs, flags=flags,
                     display_priority=pr)
