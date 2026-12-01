"""Consolidation: the only place the two tracks' plans meet (designdoc2 P2-11). Plain code; nothing is dropped."""
from __future__ import annotations

from act.consolidate.classify import build_entry
from act.consolidate.match import components
from act.consolidate.normalize import panel_item, rule_item
from act.consolidate.render import order_entries
from act.contracts import ConsolidatedPlan


def consolidate(cfg, fired: list, panel_plan: dict, *, run_id: str, pass_no: int, urgent_alerts=None,
                rule_flags: dict | None = None) -> ConsolidatedPlan:
    rule_flags = rule_flags or {}
    items = []
    for fr in fired:
        items.append(rule_item(cfg, fr))
    items += [panel_item(cfg, it) for it in panel_plan.get("items", [])]
    entries = [build_entry(cfg, comp) for comp in components(items, cfg.incompatible, cfg.unknown_family)]
    for e in entries:
        for fr in e.rule_items:
            for reason in rule_flags.get(fr.rule["rule_id"], []):
                flag = f"applicability_questioned: {reason}"
                if flag not in e.flags:
                    e.flags.append(flag)
    return ConsolidatedPlan(run_id=run_id, pass_no=pass_no, entries=order_entries(cfg, entries),
                            hypotheses=list(panel_plan.get("hypotheses", [])), wellness=panel_plan.get("wellness"),
                            urgent_alerts=list(urgent_alerts or []))
