"""Critic (designdoc2 P2-9): one call, tier cheap, a fixed five-point checklist. Violations only."""
from __future__ import annotations

import json

from act import prompt_files
from act.llm.client import LLMRequest
from act.llm_track.blocks import render_block

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["violations"],
          "properties": {"violations": {"type": "array", "items": {
              "type": "object", "additionalProperties": False, "required": ["item_id", "check_no", "reason"],
              "properties": {"item_id": {"type": ["string", "null"]}, "check_no": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
                             "reason": {"type": "string"}}}}}}


def plan_text(plan: dict) -> str:
    items = [{k: it.get(k) for k in ("item_id", "action_type", "target", "priority", "retest_days", "why", "cites",
                                     "person_text")} for it in plan.get("items", [])]
    hyps = [{k: h.get(k) for k in ("item_id", "name", "bucket", "for", "against", "cant_miss")}
            for h in plan.get("hypotheses", [])]
    return "DRAFT PLAN\n" + json.dumps({"items": items, "hypotheses": hyps, "wellness": plan.get("wellness")}, indent=1)


def critic(view, plan: dict, gw, *, pass_no: int = 0) -> list[dict] | None:
    version, system = prompt_files.load("critic")
    core, _ = render_block("core", view)
    req = LLMRequest(role="critic", tier="cheap", system=system, blocks=[core, plan_text(plan)], schema=SCHEMA,
                     prompt_version=version, meta={"pass_no": pass_no})
    res = gw.call(req, optional_step="critic")
    if res is None:
        return None
    if not res.data:
        return []
    ids = {it["item_id"] for it in plan.get("items", [])} | {h["item_id"] for h in plan.get("hypotheses", [])}
    out = []
    for v in res.data.get("violations", []):
        iid = v.get("item_id")
        out.append({"item_id": iid if iid in ids else None, "reason": f"critic_{v.get('check_no')}",
                    "detail": v.get("reason"), "fix": "patch" if iid in ids else "note"})
    return out
