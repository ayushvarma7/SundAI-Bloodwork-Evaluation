"""The LLM track for one snapshot (designdoc2 P2-5 to P2-10), as one function.

    triage (data only) -> depth -> quick pass | seated doctors -> digest -> panel adjudicator -> ranking
    -> verify / patch / critic -> panel plan

Isolation by construction (section 9.1): this module receives a SnapshotLLMView (no `variables`, no fired rules)
and an LLMTrackConfig (no rules, no rule variables). It never imports act.rules_adapter.
"""
from __future__ import annotations

import dataclasses
from typing import Any

from act.contracts import PanelPlan
from act.llm_track import baseline as bl
from act.llm_track import panel_adjudicator, quick_pass, rare_matcher, seats
from act.llm_track.digest import aggregate_needs, build_digest
from act.llm_track.doctors import run_doctors
from act.llm_track.patch import verify_and_patch
from act.llm_track.ranking import rank
from act.llm_track.triage import triage
from act.llm_track.verify import ruled_out_from_view


def assess(view, cfg) -> tuple[Any, dict, list]:
    """Baseline/RCV, rare-disease matches and triage, from the view's data only (Q6)."""
    facts = list(view.facts)
    sig = cfg.triage["signals"]["rcv"]
    base = bl.assess(facts, cfg.biovariation, float(sig.get("z", 1.96)), int(sig.get("trend_min_points", 3)))
    rare = rare_matcher.match(facts, view.concepts, cfg.hpo_annotations) if cfg.hpo_annotations.exists() else []
    tr = triage(facts, view.concepts, list(view.cards), base, rare, cfg.triage, valid_at=view.valid_at,
                last_run_at=view.last_run_at)
    return tr, base, rare


def merge_wellness(drafts: list[dict], cap: int = 3) -> dict | None:
    """Union of the drafts' wellness sections, deduped by text; items with more citations first."""
    secs = ("going_well", "watching", "work_on")
    if not any(d.get("wellness") for d in drafts):
        return None
    out: dict[str, list] = {s: [] for s in secs}
    for s in secs:
        seen: dict[str, dict] = {}
        for d in drafts:
            for it in (d.get("wellness") or {}).get(s) or []:
                k = " ".join((it.get("text") or "").lower().split())
                if not k:
                    continue
                if k in seen:
                    seen[k]["cites"] = list(dict.fromkeys([*seen[k]["cites"], *it.get("cites", [])]))
                else:
                    seen[k] = {"text": it["text"], "cites": list(it.get("cites") or [])}
        out[s] = sorted(seen.values(), key=lambda x: -len(x["cites"]))[:cap]
    return out


def run_track(view, cfg, gw, *, run_id: str, pass_no: int = 0, seed: int = 0, inferred_ids=None,
              force_depth: str | None = None) -> dict:
    """Returns {panel_plan (dict), view (with triage extras), prompts, drafts, mode, depth, seats, flags, triage}."""
    tr, base, rare = assess(view, cfg)
    depth = force_depth or tr.depth
    extras = {**view.extras, "mode": tr.mode, "depth": depth, "baseline": base, "rare": rare, "flags": tr.flags,
              "symptom_concepts": list(cfg.triage.get("symptom_concepts", []))}
    v = dataclasses.replace(view, extras=extras)
    ruled_out = ruled_out_from_view(v)
    sym = set(cfg.triage.get("symptom_concepts", []))
    prompts, drafts, seat_map, seat_status, seat_notes = {}, {}, {}, {}, {}
    if depth == "quick":
        data, _manifest = quick_pass.quick_pass(v, gw, cfg, pass_no=pass_no)
        plan = quick_pass.to_plan(data, cfg)
        report = verify_and_patch(v, plan, gw, cfg, mode=tr.mode, depth=depth, inferred_ids=inferred_ids,
                                  ruled_out=ruled_out, symptom_concepts=sym,
                                  run_critic=bool(cfg.loop.get("critic_on_quick", False)), pass_no=pass_no)
        notes, needs, blind, ranking = [], [], [], []
        if data is None:
            seat_status["quick_pass"] = "failed"
    else:
        seated_ids = seats.fill(cfg.seats, depth, tr.mode, tr.flags)
        personas = {s: cfg.doctors[d] for s, d in seated_ids.items()}
        results = run_doctors(personas, v, gw, cfg, pass_no=pass_no)
        for r in results:
            prompts[r.doctor_id] = r.prompt
            seat_map[r.seat] = cfg.doctors[r.doctor_id].ref
            seat_status[r.doctor_id] = r.status
            if r.reasons or r.cite_violations or r.repaired:
                seat_notes[r.doctor_id] = {"reasons": list(r.reasons), "cite_violations": list(r.cite_violations),
                                           "repaired": r.repaired}
            if r.draft is not None and r.status != "abstained":
                drafts[r.doctor_id] = r.draft
        dl = list(drafts.values())
        digest = build_digest(cfg, dl)
        adj = panel_adjudicator.adjudicate(v, digest, gw, cfg, mode=tr.mode, seed=seed, pass_no=pass_no)
        plan = {"items": adj["items"], "hypotheses": adj["hypotheses"], "wellness": merge_wellness(dl)}
        report = verify_and_patch(v, plan, gw, cfg, mode=tr.mode, depth=depth, inferred_ids=inferred_ids,
                                  ruled_out=ruled_out, symptom_concepts=sym, run_critic=True, pass_no=pass_no)
        ranking = rank([dict(h, hid=h.get("hid") or h["key"]) for h in plan["hypotheses"]],
                       adj.get("test_likelihoods") or [], cfg.test_costs)
        notes = adj["notes"]
        needs = aggregate_needs(dl)
        blind = list(dict.fromkeys(b for d in dl for b in d.get("blind_spots", [])))
    pp = PanelPlan(run_id=run_id, pass_no=pass_no, hypotheses=plan.get("hypotheses", []), items=plan.get("items", []),
                   wellness=plan.get("wellness"), test_ranking=ranking, needs=needs, blind_spots=blind,
                   resolution_notes=notes, verification=report, seats=seat_status)
    return {"panel_plan": pp.model_dump(mode="json"), "view": v, "prompts": prompts, "drafts": drafts,
            "mode": tr.mode, "depth": depth, "seats": seat_map, "flags": tr.flags, "seat_notes": seat_notes,
            "triage": {"flags": tr.flags, "mode": tr.mode, "depth": depth, "out_of_range": tr.out_of_range,
                       "symptoms": tr.symptoms, "findings": tr.findings,
                       "baseline": {k: {kk: vv for kk, vv in b.items() if kk != "fact_ids"} for k, b in base.items()},
                       "rare": rare[:5]}}
