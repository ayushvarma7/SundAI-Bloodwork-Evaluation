"""Patch (designdoc2 P2-9): only the failing items, with their violations and their cited facts, go to the patch
model; it returns replacement items only. Verify runs again; at most patch_max_passes, after which failing items
are kept but marked unverified with the reason. Every other item stays byte-identical."""
from __future__ import annotations

import copy
import json

from act import prompt_files
from act.llm.client import LLMRequest
from act.llm_track.critic import critic
from act.llm_track.panel_adjudicator import _fact_contents
from act.llm_track.person_text import stale_template, template
from act.llm_track.verify import Verifier, apply_removals

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["replacements"],
          "properties": {"replacements": {"type": "array", "items": {"type": "object"}}}}
EDITABLE = {"action_type", "target", "target_detail", "priority", "retest_days", "why", "cites", "person_text",
            "name", "bucket", "for", "against", "text"}


def _find(plan: dict, iid: str) -> tuple[str, int] | None:
    for coll in ("items", "hypotheses"):
        for i, x in enumerate(plan.get(coll, [])):
            if x["item_id"] == iid:
                return coll, i
    return None


def patch_once(view, plan: dict, violations: list[dict], gw, cfg, *, pass_no: int = 0) -> list[str] | None:
    by_item: dict[str, list[dict]] = {}
    for v in violations:
        if v["fix"] == "patch" and v.get("item_id"):
            by_item.setdefault(v["item_id"], []).append(v)
    if not by_item:
        return []
    items = []
    for iid in by_item:
        loc = _find(plan, iid)
        if loc:
            items.append(copy.deepcopy(plan[loc[0]][loc[1]]))
    version, system = prompt_files.load("patch")
    lines = ["FAILING ITEMS"]
    for it in items:
        lines.append(json.dumps({k: it.get(k) for k in it if k in EDITABLE | {"item_id"}}))
        lines.append("  violations: " + "; ".join(f"{v['reason']}" + (f" ({v.get('detail')})" if v.get("detail") else "")
                                                 for v in by_item[it["item_id"]]))
        lines += _fact_contents(view, list(it.get("cites") or it.get("for") or []))
    lines.append(f"Allowed action types: {', '.join(cfg.ACTION_TYPES)}. Allowed priorities: {', '.join(cfg.PRIORITIES)}. "
                 f"Allowed retest_days: {', '.join(map(str, cfg.RETEST_DAYS))} or null.")
    req = LLMRequest(role="patch", tier="adjudicator", system=system, blocks=["\n".join(lines)], schema=SCHEMA,
                     prompt_version=version, meta={"pass_no": pass_no, "items": items, "retest_days": cfg.RETEST_DAYS})
    res = gw.call(req, optional_step="patch")
    if res is None:
        return None
    changed = []
    for rep in (res.data or {}).get("replacements", []):
        loc = _find(plan, rep.get("item_id", ""))
        if loc is None or rep["item_id"] not in by_item:
            continue
        coll, i = loc
        old = plan[coll][i]
        new = copy.deepcopy(old)
        for k, v in rep.items():
            if k in EDITABLE:
                new[k] = v
        if coll == "items" and (new.get("action_type"), new.get("target")) != (old.get("action_type"), old.get("target")):
            # the action changed: text and family written for the old action no longer apply (PR-013). item_id and key
            # stay as they are, because supporters, resolution notes and reports refer to them; consolidation
            # recomputes the family from action_type when it matches.
            new["family"] = cfg.family(new.get("action_type"))
            # live (Groq, SYN-002): the patch model echoed the old referral text back unchanged, so "missing" is
            # not enough; also regenerate when the text is unchanged or is another action's template
            text = rep.get("person_text")
            if not text or text == old.get("person_text") or stale_template(new):
                new["person_text"] = template(new)
                new.setdefault("notes", []).append("person_text regenerated after the action changed")
        new.setdefault("notes", []).append(f"patched (pass {pass_no})")
        plan[coll][i] = new
        changed.append(rep["item_id"])
    return changed


def verify_and_patch(view, plan: dict, gw, cfg, *, mode: str, depth: str, inferred_ids=None, ruled_out=None,
                     symptom_concepts=None, run_critic: bool = True, pass_no: int = 0) -> dict:
    """Mutates plan in place. Returns a report: violations per round, removed, unverified, critic result."""
    max_passes = int(cfg.loop.get("patch_max_passes", 2))
    ver = Verifier(view, cfg, mode=mode, depth=depth, inferred_ids=inferred_ids, symptom_concepts=symptom_concepts)
    report = {"rounds": [], "removed": [], "unverified": {}, "critic": None, "patched": []}
    for rnd in range(max_passes + 1):
        viol = ver.verify(plan, ruled_out)
        report["rounds"].append(viol)
        report["removed"] += [x["item_id"] for x in apply_removals(plan, viol)]
        patchable = [v for v in viol if v["fix"] == "patch"]
        if not patchable:
            break
        if rnd == max_passes:
            for v in patchable:
                report["unverified"].setdefault(v["item_id"], []).append(v["reason"])
            break
        changed = patch_once(view, plan, patchable, gw, cfg, pass_no=pass_no)
        if changed is None:  # budget: degrade
            for v in patchable:
                report["unverified"].setdefault(v["item_id"], []).append(v["reason"] + " (patch skipped: budget)")
            break
        report["patched"] += changed
    _mark_unverified(plan, report["unverified"])
    # the critic runs only after verification passes, so it never spends tokens on schema errors (P6)
    if report["unverified"] or not run_critic:
        report["critic"] = {"skipped": "verification failed" if report["unverified"] else "not run at this depth"}
        return report
    cv = critic(view, plan, gw, pass_no=pass_no)
    if cv is None:
        report["critic"] = {"skipped": "budget"}
        return report
    report["critic"] = {"violations": cv}
    patchable = [v for v in cv if v["fix"] == "patch"]
    if patchable:
        changed = patch_once(view, plan, patchable, gw, cfg, pass_no=pass_no)
        if changed:
            report["patched"] += changed
        after = ver.verify(plan, ruled_out)
        report["rounds"].append(after)
        report["removed"] += [x["item_id"] for x in apply_removals(plan, after)]
        still = {v["item_id"] for v in after if v["fix"] == "patch"}
        for v in patchable:
            if changed is None or v["item_id"] not in (changed or []) or v["item_id"] in still:
                report["unverified"].setdefault(v["item_id"], []).append(v["reason"])
        _mark_unverified(plan, report["unverified"])
    return report


def _mark_unverified(plan: dict, unverified: dict) -> None:
    for coll in ("items", "hypotheses"):
        for x in plan.get(coll, []):
            if x["item_id"] in unverified:
                x["unverified"] = sorted(set(unverified[x["item_id"]]))
