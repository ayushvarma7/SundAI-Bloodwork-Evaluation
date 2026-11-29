"""The final adjudicator loop and its routes (designdoc2 P2-12).

    pass 0  = rule plan + panel plan (stored permanently) -> consolidate
    loop:
      stop_check()            -> deliver if a stop condition holds
      final_adjudicator()     -> one route per open conflict
      apply routes            -> updated rule plan and/or panel plan (new snapshot if data arrived)
      consolidate()           -> next pass

Routes never delete or edit a rule item. reask_panel asks only the doctors who supported the panel item, with the
fixed re-ask template; request_data calls Part 1 request_fields(wait_seconds=...) and, if facts arrive, re-runs
both tracks from scratch on a child snapshot (at most max_data_requests per run); flag_rule keeps the rule item,
adds an applicability flag and queues a feedback row; show_both freezes the conflict for the clinician.
"""
from __future__ import annotations

import copy
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

from act.consolidate import consolidate
from act.final_loop import adjudicator as fadj
from act.final_loop.monitors import finalize, new_pass_monitor
from act.final_loop.reask import build_reask_prompt, judge
from act.final_loop.stop import conflict_state, open_conflicts, oscillating, plan_signature, stop_check
from act.llm_track.doctors import allowed_cites


@dataclass
class LoopContext:
    cfg: object
    run_id: str
    fired: list
    panel_plan: dict
    view: object
    prompts: dict           # doctor_id -> Prompt (first-pass)
    drafts: dict            # doctor_id -> draft
    gw: object
    seed: int
    snapshot: object
    api: object = None
    rerun: Callable | None = None   # (child snapshot) -> dict(fired, panel_plan, view, prompts, drafts)
    snapshot_from_parent: Callable | None = None
    urgent_alerts: list = field(default_factory=list)
    rule_flags: dict = field(default_factory=dict)      # rule_id -> [reasons]
    handled: dict = field(default_factory=dict)         # (type, a, b) -> route
    frozen: set = field(default_factory=set)            # (type, a, b)
    feedback_rows: list = field(default_factory=list)   # flag_rule rows for the rules team
    data_requests: int = 0
    snapshots: list = field(default_factory=list)


def _sig(c: dict) -> tuple:
    return (c["type"], c["a"], c["b"])


def apply_state(lc: LoopContext, plan) -> None:
    for e in plan.entries:
        for c in e.conflicts:
            h = lc.handled.get(_sig(c))
            if h:
                c["handled"] = h
            if _sig(c) in lc.frozen:
                c["handled"] = c.get("handled") or "show_both"
                e.frozen = True
        if e.conflicts and all(c.get("handled") == "show_both" for c in e.conflicts):
            e.frozen = True


def _conflict_view(lc: LoopContext, plan, c: dict) -> dict | None:
    e = next(x for x in plan.entries if x.entry_id == c["entry_id"])
    fr = next((r for r in e.rule_items if f"rule:{r.rule['rule_id']}" in (c["a"], c["b"])), None)
    pi = next((p for p in e.panel_items if f"panel:{p['item_id']}" in (c["a"], c["b"])), None)
    if fr is None or pi is None:
        return None
    return {**c, "rule": fr, "panel_item": pi,
            "positions": {"rule": fadj.rule_position(fr, lc.view), "panel": fadj.panel_position(pi, lc.view)}}


def _opposing(fr, view, cfg) -> dict:
    r = fr.rule
    pos = fadj.rule_position(fr, view)
    return {"action_types": list(r["action_types"]), "targets": list(r.get("tests") or []), "priority": r["priority"],
            "retest_days": r.get("retest_days"), "action_text_doctor": r["action_text_doctor"],
            "source": r.get("source"), "section": r.get("section"), "cited_facts": pos["evidence"],
            "cite_ids": pos["cites"]}


def _adopt(cfg, item: dict, fr) -> dict:
    """The panel item changed to the alternative (the guideline position on the same target)."""
    r = fr.rule
    new = copy.deepcopy(item)
    tgt = item["target"]
    targets = {cfg.normalize_target(t) for t in r.get("tests") or []}
    ats = list(r["action_types"])
    pick = next((a for a in ats if cfg.family(a) == item["family"]), None) if (tgt in targets or "*" in targets) else None
    if pick is None:
        pick = next((a for a in ats if cfg.family(a) != cfg.unknown_family), ats[0])
    new.update(action_type=pick, family=cfg.family(pick), priority=r["priority"], retest_days=r.get("retest_days"))
    new["item_id"] = new["key"] = f"{new['family']}:{tgt}"
    new.setdefault("notes", []).append(f"changed to the alternative position after re-ask ({r['rule_id']})")
    return new


def reask_panel(lc: LoopContext, cv: dict, mon: dict, pass_no: int) -> bool:
    item, fr = cv["panel_item"], cv["rule"]
    opposing = _opposing(fr, lc.view, lc.cfg)
    votes = Counter()
    for doc_id, aid in item.get("supporters", []):
        prompt, draft = lc.prompts.get(doc_id), lc.drafts.get(doc_id)
        if prompt is None or draft is None:
            continue
        own = next((a for a in draft.get("actions", []) if a.get("aid") == aid), None)
        if own is None:
            continue
        req = build_reask_prompt(doc_id, prompt, own, opposing)
        req.meta["pass_no"] = pass_no
        res = lc.gw.call(req, required_step=f"reask:{doc_id}")
        if res is None:
            votes["keep"] += 1
            continue
        allowed = allowed_cites(prompt) | set(opposing["cite_ids"])
        decision, violation = judge(res.data, own, allowed)
        if violation == "deference_without_evidence":
            mon["deference_without_evidence"] += 1
        votes[decision] += 1
        mon[f"reask_{decision}"] += 1
    if not votes:
        return False
    top = votes.most_common()
    if len(top) > 1 and top[0][1] == top[1][1]:
        return False  # tie: keep the original
    decision = top[0][0]
    items = lc.panel_plan["items"]
    idx = next((i for i, x in enumerate(items) if x["item_id"] == item["item_id"]), None)
    if idx is None or decision == "keep":
        return False
    if decision == "drop":
        items.pop(idx)
    else:
        items[idx] = _adopt(lc.cfg, items[idx], fr)
        mon["flips_toward_rule"] += 1
    return True


def request_data(lc: LoopContext, cv: dict, route: dict, mon: dict) -> bool:
    max_req = int(lc.cfg.loop.get("max_data_requests", 1))
    if lc.data_requests >= max_req or lc.api is None:
        lc.handled[_sig(cv)] = "show_both"
        lc.frozen.add(_sig(cv))
        route["refused"] = f"max_data_requests ({max_req}) reached" if lc.api is not None else "no Part 1 API"
        return False
    lc.data_requests += 1
    mon["data_requests"] += 1
    fields = route.get("fields") or []
    proposals, questions = [], []
    for f in fields:
        kind = f.get("kind") if f.get("kind") in ("measurement", "state", "event", "reported") else "measurement"
        proposals.append({"name": f["name"].replace("_", " "), "description": f.get("description") or f["name"],
                          "kind": kind})
        if kind == "reported":
            questions.append(f)
    new_ids: list[str] = []
    if proposals:
        results = lc.api.request_fields(proposals, requested_by=f"run:{lc.run_id}", reason=route.get("reason", ""),
                                        wait_seconds=int(lc.cfg.loop.get("backfill_timeout", 30)))
        for r in results:
            new_ids += list(getattr(r, "new_fact_ids", None) or [])
    for q in questions:  # questions to the person never block the loop
        key = f"{lc.cfg.family('ask_patient')}:{lc.cfg.normalize_target(q['name'])}"
        if not any(x["item_id"] == key for x in lc.panel_plan["items"]):
            lc.panel_plan["items"].append({
                "item_id": key, "key": key, "action_type": "ask_patient", "family": lc.cfg.family("ask_patient"),
                "target": lc.cfg.normalize_target(q["name"]), "target_detail": q.get("description"),
                "priority": "routine", "retest_days": None, "why": route.get("reason", ""), "cites": [],
                "supports": [], "support": 0, "of": 0, "supporters": [],
                "person_text": f"Your care team has a question for you: {q.get('description') or q['name']}",
                "person_text_source": "template", "origin": "final_adjudicator"})
    mon["data_yield"] += len(new_ids)
    route["new_fact_ids"] = new_ids
    if new_ids and lc.rerun is not None and lc.snapshot_from_parent is not None:
        child = lc.snapshot_from_parent(lc.snapshot)
        lc.snapshots.append(child.snapshot_id)
        out = lc.rerun(child)
        lc.snapshot, lc.fired, lc.panel_plan, lc.view = child, out["fired"], out["panel_plan"], out["view"]
        lc.prompts, lc.drafts = out["prompts"], out["drafts"]
        route["child_snapshot"] = child.snapshot_id
        return True
    if not new_ids:
        lc.handled[_sig(cv)] = "show_both"
        lc.frozen.add(_sig(cv))
    return bool(questions)


def flag_rule(lc: LoopContext, cv: dict, route: dict, mon: dict) -> bool:
    rid = cv["rule"].rule["rule_id"]
    reason = route.get("applicability_reason") or route.get("reason") or "applicability questioned"
    cites = route.get("cites") or []
    text = reason + (f" ({', '.join(cites)})" if cites else "")
    if text not in lc.rule_flags.setdefault(rid, []):
        lc.rule_flags[rid].append(text)
        lc.feedback_rows.append({"rule_id": rid, "run_id": lc.run_id, "person_id": lc.snapshot.person_id,
                                 "reason": reason, "cites": ";".join(cites), "source": "final_adjudicator"})
        mon["rules_flagged"] += 1
    lc.handled[_sig(cv)] = "flag_rule"
    return True


def run_loop(lc: LoopContext, store=None) -> dict:
    cfg = lc.cfg
    max_passes = int(cfg.loop.get("max_passes", 3))
    plan = consolidate(cfg, lc.fired, lc.panel_plan, run_id=lc.run_id, pass_no=0, urgent_alerts=lc.urgent_alerts)
    apply_state(lc, plan)
    passes: list[dict] = [{"pass_no": 0, "open_conflicts": len(open_conflicts(plan)), "routes": [],
                           "plan": plan.model_dump(mode="json")}]
    # a pass that cut a child snapshot (new data arrived) is a change even if the re-run plans look the same
    history = [(lc.snapshot.snapshot_id, plan_signature(plan))]
    states = [conflict_state(plan)]
    pass_no, stop, degraded = 0, None, False
    while True:
        osc = oscillating(states)
        if osc:
            for s in osc:
                lc.frozen.add(s)
                lc.handled[s] = "show_both"
            apply_state(lc, plan)
            passes[-1]["oscillation_frozen"] = sorted([list(s) for s in osc])
        stop = stop_check(plan, history=history, states=states, pass_no=pass_no, max_passes=max_passes,
                          budget_exhausted=lc.gw.budget.exhausted)
        if stop is None and pass_no >= 1 and not lc.gw.budget.allow_optional("final_loop_extra_passes"):
            stop = "budget"
        if stop:
            break
        conflicts = [cv for cv in (_conflict_view(lc, plan, c) for c in open_conflicts(plan)) if cv is not None]
        if not conflicts:
            stop = "no_open_conflicts"
            break
        mon = new_pass_monitor()
        mon["conflicts"] = len(conflicts)
        routes = fadj.adjudicate(conflicts, lc.view, lc.gw, seed=lc.seed, pass_no=pass_no + 1)
        if routes is None:
            stop, degraded = "budget", True
            break
        changed_any = False
        snap_before = lc.snapshot.snapshot_id
        for cv, route in zip(conflicts, routes):
            mon["routes"][route["route"]] += 1
            if lc.snapshot.snapshot_id != snap_before:
                # both tracks were re-run on a child snapshot earlier in this pass: the remaining routes refer to
                # the parent's plans, so they are not applied; the next pass adjudicates the new plans
                route["skipped"] = "superseded by the re-run on the child snapshot"
                continue
            # re-resolve against the current panel plan: an earlier route in this pass may have changed it
            cur = next((x for x in lc.panel_plan["items"] if x["item_id"] == cv["panel_item"]["item_id"]), None)
            if route["route"] == "reask_panel":
                if cur is None:
                    continue
                cv = dict(cv, panel_item=cur)
                changed_any |= reask_panel(lc, cv, mon, pass_no + 1)
            elif route["route"] == "request_data":
                changed_any |= request_data(lc, cv, route, mon)
            elif route["route"] == "flag_rule":
                changed_any |= flag_rule(lc, cv, route, mon)
            else:
                lc.handled[_sig(cv)] = "show_both"
                lc.frozen.add(_sig(cv))
        pass_no += 1
        plan = consolidate(cfg, lc.fired, lc.panel_plan, run_id=lc.run_id, pass_no=pass_no,
                           urgent_alerts=lc.urgent_alerts, rule_flags=lc.rule_flags)
        apply_state(lc, plan)
        history.append((lc.snapshot.snapshot_id, plan_signature(plan)))
        states.append(conflict_state(plan))
        passes.append({"pass_no": pass_no, "open_conflicts": len(open_conflicts(plan)),
                       "routes": [{k: v for k, v in r.items()} for r in routes], "monitors": finalize(mon),
                       "plan": plan.model_dump(mode="json"), "changed": changed_any})
    if stop == "budget":
        degraded = True
    plan.trail = [{k: v for k, v in p.items() if k != "plan"} for p in passes]
    return {"plan": plan, "passes": passes, "stop": stop, "degraded": degraded}
