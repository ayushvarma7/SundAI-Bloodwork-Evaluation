"""Final adjudicator (designdoc2 P2-12): sees Position A and Position B in seeded random order with no source
labels, each with its action, priority, timing and evidence rendered as content, plus the case card core. It only
routes: reask_panel | request_data | flag_rule | show_both. It cannot delete or edit items."""
from __future__ import annotations

import random

from act import prompt_files
from act.llm.client import LLMRequest
from act.llm_track.blocks import render_block
from act.llm_track.panel_adjudicator import _fact_contents

ROUTES = ["reask_panel", "request_data", "flag_rule", "show_both"]
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["routes"],
          "properties": {"routes": {"type": "array", "items": {
              "type": "object", "additionalProperties": False,
              "required": ["conflict_id", "route", "reason", "fields", "applicability_reason", "cites"],
              "properties": {
                  "conflict_id": {"type": "string"}, "route": {"type": "string", "enum": ROUTES},
                  "reason": {"type": "string"},
                  "fields": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                        "required": ["name", "description", "kind"],
                                                        "properties": {"name": {"type": "string"},
                                                                       "description": {"type": "string"},
                                                                       "kind": {"type": "string"}}}},
                  "applicability_reason": {"type": ["string", "null"]},
                  "cites": {"type": "array", "items": {"type": "string"}}}}}}}


def rule_position(fr, view) -> dict:
    r = fr.rule
    aliases = view.alias_of()
    cites = [aliases[fid] for v in fr.inputs.values() for fid in v.fact_ids if fid in aliases]
    return {"actions": ", ".join(r["action_types"]), "targets": ", ".join(r.get("tests") or []),
            "priority": r["priority"], "timing": f"{r['retest_days']} days" if r.get("retest_days") else "none",
            "statement": r["action_text_doctor"], "basis": f"{r.get('source', '')} {r.get('section', '')}".strip(),
            "cites": cites, "evidence": _fact_contents(view, cites)}


def panel_position(item: dict, view) -> dict:
    return {"actions": item["action_type"], "targets": item["target"], "priority": item.get("priority"),
            "timing": f"{item['retest_days']} days" if item.get("retest_days") else "none",
            "statement": item.get("why", ""), "basis": "clinical reasoning from the cited facts",
            "cites": list(item.get("cites") or []), "evidence": _fact_contents(view, list(item.get("cites") or []))}


def _render(pos: dict) -> list[str]:
    out = [f"  proposes: {pos['actions']} on {pos['targets']}; priority {pos['priority']}; timing {pos['timing']}",
           f"  statement: {pos['statement']}", f"  basis: {pos['basis']}", "  evidence:"]
    return out + (pos["evidence"] or ["    (none cited)"])


def build_request(conflicts: list[dict], view, *, seed: int, pass_no: int) -> tuple[LLMRequest, dict]:
    rng = random.Random(seed * 1000 + pass_no)
    version, system = prompt_files.load("final_adjudicator")
    core, _ = render_block("core", view)
    lines, order, labels = ["OPEN CONFLICTS"], {}, {}
    for i, c in enumerate(conflicts, 1):
        pa, pb = c["positions"]["rule"], c["positions"]["panel"]
        pair = [("x", pa), ("y", pb)]
        rng.shuffle(pair)
        order[c["conflict_id"]] = [p[0] for p in pair]
        # blind: the stored conflict id names the sources ("rule:...", "panel:...") and its detail is written in
        # source order, so the prompt shows an opaque label and the type only (positions carry timing/priority)
        label = f"C{i}"
        labels[label] = c["conflict_id"]
        lines.append(f"Conflict {label} (type: {c['type']})")
        lines.append("Position A")
        lines += _render(pair[0][1])
        lines.append("Position B")
        lines += _render(pair[1][1])
    req = LLMRequest(role="final_adjudicator", tier="adjudicator", system=system, blocks=[core, "\n".join(lines)],
                     schema=SCHEMA, prompt_version=version,
                     meta={"pass_no": pass_no, "conflicts": [{"conflict_id": c["conflict_id"], "type": c["type"]}
                                                             for c in conflicts], "order": order, "labels": labels})
    return req, order


def adjudicate(conflicts: list[dict], view, gw, *, seed: int, pass_no: int) -> list[dict] | None:
    req, _ = build_request(conflicts, view, seed=seed, pass_no=pass_no)
    res = gw.call(req, required_step="final_adjudicator")
    if res is None:
        return None
    labels = req.meta.get("labels", {})
    got = {}
    for r in (res.data or {}).get("routes", []):
        if r.get("route") in ROUTES:
            cid = labels.get(r.get("conflict_id"), r.get("conflict_id"))   # the model answers with the blind label
            got[cid] = dict(r, conflict_id=cid)
    return [got.get(c["conflict_id"]) or {"conflict_id": c["conflict_id"], "route": "show_both",
                                          "reason": "no route returned", "fields": [], "applicability_reason": None,
                                          "cites": []} for c in conflicts]
