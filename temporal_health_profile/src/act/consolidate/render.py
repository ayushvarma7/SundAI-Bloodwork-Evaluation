"""Doctor and person views of a consolidated plan (designdoc2 P2-11, P2-13).

Doctor view: rule items show action_text_doctor verbatim, citations, the variables used with values and fact ids,
the team-judgment badge, and "used self-reported ethnicity" when a sensitive variable was used. Panel items show
the panel's text, citations and support. Person view: rule items in action_text_patient (verbatim), panel items in
person_text; never doctor text, rule ids, support counts or hypotheses.
"""
from __future__ import annotations

LABEL_ORDER = {"guideline+panel": 0, "tracks_disagree": 1, "guideline": 2, "panel": 2}


def order_entries(cfg, entries: list) -> list:
    def key(e):
        urgent = any(fr.urgent for fr in e.rule_items) or e.display_priority == "urgent"
        single = 0 if e.label == "guideline+panel" else 1
        return (0 if urgent else 1, cfg.priority_rank(e.display_priority), single, e.entry_id)

    return sorted(entries, key=key)


def doctor_view(plan, cfg) -> list[dict]:
    out = []
    for e in plan.entries:
        rules = []
        for fr in e.rule_items:
            r = fr.rule
            rules.append({
                "rule_id": r["rule_id"], "text": r["action_text_doctor"], "priority": r["priority"],
                "retest_days": r["retest_days"], "citations": r.get("citations", []), "pathway": r.get("pathway"),
                "team_judgment": bool(r.get("team_judgment")),
                "variables": {n: {"value": v.value, "unit": v.unit, "fact_ids": v.fact_ids, "status": v.status}
                              for n, v in fr.inputs.items()},
                "sensitive_note": "used self-reported ethnicity" if any(v.sensitive for v in fr.inputs.values()) else None,
                "needs_signoff": sorted(n for n, v in fr.inputs.items() if v.status == "needs_signoff"),
            })
        panel = [{"key": p["key"], "action_type": p["action_type"], "target": p["target"], "priority": p.get("priority"),
                  "retest_days": p.get("retest_days"), "text": p.get("why", ""), "cites": p.get("cites", []),
                  "support": f"{p.get('support', 0)} of {p.get('of', 0)} doctors", "unverified": p.get("unverified")}
                 for p in e.panel_items]
        out.append({"entry_id": e.entry_id, "label": e.label, "display_priority": e.display_priority,
                    "rules": rules, "panel": panel, "conflicts": e.conflicts, "flags": e.flags})
    return out


def person_view(plan, cfg) -> dict:
    items = []
    for e in plan.entries:
        texts = [fr.rule["action_text_patient"] for fr in e.rule_items]
        texts += [p["person_text"] for p in e.panel_items if p.get("person_text") and p.get("action_type") != "no_action"
                  or (p.get("action_type") == "no_action" and not e.rule_items and p.get("person_text"))]
        fams = {cfg.family(at) for fr in e.rule_items for at in fr.rule["action_types"]} | \
               {cfg.family(p["action_type"]) for p in e.panel_items}
        section = ("needs_a_doctor" if fams & {"visit", "urgent"} else "retest" if "test" in fams else "work_on"
                   if fams & {"lifestyle"} else "watching" if fams & {"monitor"} else "other")
        for t in texts:
            items.append({"section": section, "text": t, "priority": e.display_priority})
    wellness = {}
    for sec in ("going_well", "watching", "work_on"):
        wellness[sec] = [w["text"] for w in ((plan.wellness or {}).get(sec) or [])]
    return {"items": items, "wellness": wellness}
