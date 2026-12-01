"""End-to-end Part 2 run (designdoc2 section 4.1):

    trigger -> snapshot -> rules adapter -> urgent alerts -> LLM track (triage, quick pass or doctors, digest,
    panel adjudicator, verify / critic / patch) -> consolidate -> final adjudicator loop -> run record
    -> write-back (FB1, FB6, FB8)

Pass 0 (the rule plan and the panel plan before any feedback) is stored permanently in the append-only run store
before the loop starts, and the loop works on copies (F9).

This is one of the modules allowed to see both tracks (section 9.1). The LLM track itself (act.llm_track.track)
receives only the rules-free SnapshotLLMView and the LLMTrackConfig.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from accum.ids import sha256_hex
from accum.models import now_utc, utc
from accum.part2_api import Part2API
from act.contracts import RunRecord, Snapshot
from act.feedback import rule_candidates
from act.feedback.needs import NeedTracker
from act.feedback.writeback import write_back_detailed
from act.final_loop.monitors import aggregate
from act.final_loop.routes import LoopContext, run_loop
from act.llm.gateway import Gateway
from act.llm_track.track import run_track
from act.review.delivery import review_reasons
from act.rules_adapter.adapter import RulesAdapter
from act.rules_adapter.urgent import raise_alerts
from act.run.budget import Budget
from act.run.record import RunStore
from act.run.scans import scan_run
from act.run.snapshot import build_snapshot, llm_view
from act.run.trigger import RunRequest, Trigger

INFERRED = ("hypothesis", "plan", "question")


@dataclass
class RunOutcome:
    run_id: str
    record: RunRecord
    snapshot: Snapshot
    rules: Any
    track: dict
    pass0: dict
    plan: Any                           # final ConsolidatedPlan
    loop: dict
    alerts: list[str]
    scans: dict
    written: list[str] = field(default_factory=list)
    write_skipped: list[dict] = field(default_factory=list)
    needs_activated: list[dict] = field(default_factory=list)
    feedback_files: list[str] = field(default_factory=list)


class Pipeline:
    """One Part 2 workspace: a Part 1 context, a configuration, a run store and an LLM client (real or fake)."""

    def __init__(self, ctx, cfg, llm, *, store: RunStore | None = None, workdir: str | Path | None = None,
                 seed: int = 0, write_back: bool = True, export_dir: str | Path | None = None):
        self.ctx = ctx
        self.api = Part2API(ctx)
        self.cfg = cfg
        self.llm = llm
        self.workdir = Path(workdir) if workdir else Path(ctx.workspace) / "part2"
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.store = store or RunStore(self.workdir / "runs.sqlite")
        self.needs = NeedTracker(self.workdir / "needs.sqlite")
        self.seed = seed
        self.write_back = write_back
        self.export_dir = Path(export_dir) if export_dir else self.workdir / "exports" / "feedback"
        self.trigger = Trigger(self.api, cfg.trigger, self.store)

    # ------------------------------------------------------------------ helpers

    def _run_id(self, person_id: str, snapshot_id: str, trigger: dict) -> str:
        n = len(self.store.runs(person_id))
        return "r-" + sha256_hex(f"{person_id}|{snapshot_id}|{json.dumps(trigger, sort_keys=True, default=str)}|{n}")[:16]

    def _last_run_at(self, person_id: str) -> datetime | None:
        runs = [r for r in self.store.runs(person_id) if r.get("started_at")]
        return max((utc(r["started_at"]) for r in runs), default=None)

    def _inferred_ids(self, person_id: str, valid_at, known_at) -> set[str]:
        sl = self.api.get_patient_slice(person_id, valid_at=valid_at, known_at=known_at, include_inferred=True)
        return {v.fact.fact_id for v in sl.facts if v.fact.kind.value in INFERRED}

    def _view(self, snap: Snapshot):
        return llm_view(snap, set(self.cfg.sensitive.get("concepts", [])), {})

    def _child_snapshot(self, person_id: str, focus: str | None, last_run_at):
        def make(parent: Snapshot) -> Snapshot:
            known = max(now_utc(), utc(parent.known_at))
            child = build_snapshot(self.api, self.cfg, person_id, valid_at=parent.valid_at, known_at=known,
                                   parent=parent.snapshot_id, focus=focus, last_run_at=last_run_at)
            return child
        return make

    # ------------------------------------------------------------------ main entry

    def run(self, person_id: str, *, trigger: dict | None = None, valid_at: datetime | None = None,
            known_at: datetime | None = None, focus: str | None = None, budget: dict | None = None,
            force_depth: str | None = None) -> RunOutcome:
        cfg, store = self.cfg, self.store
        trigger = trigger or {"manual": focus or ""}
        last_run_at = self._last_run_at(person_id)
        snap = build_snapshot(self.api, cfg, person_id, valid_at=valid_at, known_at=known_at, focus=focus,
                              last_run_at=last_run_at)
        run_id = self._run_id(person_id, snap.snapshot_id, trigger)
        store.put_snapshot(snap, run_id)
        bud = Budget(budget or cfg.budget)
        gw = Gateway(self.llm, bud, store, run_id)
        rec = RunRecord(run_id=run_id, person_id=person_id, trigger=trigger, snapshots=[snap.snapshot_id],
                        status="running", started_at=now_utc())
        store.save_run(rec)

        # rules track; urgent alerts before anything else proceeds (V5)
        rules = RulesAdapter(cfg).run(snap)
        alerts = raise_alerts(store, rules.fired, person_id)
        store.mark(run_id, "rules_done")
        urgent_ids = [fr.rule["rule_id"] for fr in rules.fired if fr.urgent]

        # LLM track (sees only the rules-free view)
        llm_cfg = cfg.for_llm_track()
        inferred = self._inferred_ids(person_id, snap.valid_at, snap.known_at)
        store.mark(run_id, "llm_track_start")
        track = run_track(self._view(snap), llm_cfg, gw, run_id=run_id, pass_no=0, seed=self.seed,
                          inferred_ids=inferred, force_depth=force_depth)
        rec.mode, rec.depth = track["mode"], track["depth"]
        rec.seats = dict(track["seats"])

        # pass 0, stored permanently before the loop touches anything (F9)
        rule_plan = [fr.model_dump(mode="json") for fr in rules.fired]
        pass0 = {"rule_plan": rule_plan, "panel_plan": track["panel_plan"]}
        rec.pass0 = {"rule_plan": store.put_plan(run_id, 0, "rule_plan", rule_plan),
                     "panel_plan": store.put_plan(run_id, 0, "panel_plan", track["panel_plan"])}
        if track.get("seat_notes"):  # abstain reasons and removed out-of-manifest citations (D3, D4), run record only
            store.put_plan(run_id, 0, "seat_notes", track["seat_notes"])
        store.save_run(rec)

        def rerun(child: Snapshot) -> dict:
            store.put_snapshot(child, run_id)
            rr = RulesAdapter(cfg).run(child)
            alerts.extend(raise_alerts(store, rr.fired, person_id))
            t2 = run_track(self._view(child), llm_cfg, gw, run_id=run_id, pass_no=0, seed=self.seed,
                           inferred_ids=self._inferred_ids(person_id, child.valid_at, child.known_at))
            return {"fired": rr.fired, "panel_plan": t2["panel_plan"], "view": t2["view"], "prompts": t2["prompts"],
                    "drafts": t2["drafts"]}

        lc = LoopContext(cfg=cfg, run_id=run_id, fired=list(rules.fired), panel_plan=copy.deepcopy(track["panel_plan"]),
                         view=track["view"], prompts=track["prompts"], drafts=track["drafts"], gw=gw, seed=self.seed,
                         snapshot=snap, api=self.api, rerun=rerun,
                         snapshot_from_parent=self._child_snapshot(person_id, focus, last_run_at),
                         urgent_alerts=urgent_ids)
        loop = run_loop(lc, store)
        plan = loop["plan"]
        for p in loop["passes"]:
            store.put_plan(run_id, p["pass_no"], "consolidated", p["plan"])
        final_id = store.put_plan(run_id, plan.pass_no, "final", plan.model_dump(mode="json"))
        rec.snapshots += [s for s in lc.snapshots if s not in rec.snapshots]
        rec.passes = [{k: v for k, v in p.items() if k != "plan"} for p in loop["passes"]]
        rec.final_plan_id = final_id

        # write-back and feedback (FB1, FB6, FB8)
        final_snap = lc.snapshot
        out = RunOutcome(run_id=run_id, record=rec, snapshot=final_snap, rules=rules, track=track, pass0=pass0,
                         plan=plan, loop=loop, alerts=alerts, scans={})
        plan_d = plan.model_dump(mode="json")
        if self.write_back:
            out.written, out.write_skipped = write_back_detailed(self.api, self.ctx, plan_d,
                                                                 final_snap.model_dump(mode="json"), run_id)
            self.needs.record(run_id, person_id, track["panel_plan"].get("needs", []), requested_by="panel")
            out.needs_activated = self.needs.activate_due(
                self.api, int(cfg.loop.get("min_need_votes", 2)),
                wait_seconds=float(cfg.loop.get("backfill_timeout", 30)), patients=[person_id])
        if lc.feedback_rows:
            date = utc(snap.valid_at).date().isoformat()
            out.feedback_files.append(str(rule_candidates.export_applicability_flags(self.export_dir, lc.feedback_rows,
                                                                                     date)))

        # run record: calls, budget, status
        calls = store.calls(run_id)
        rec.calls = [{"call_id": c.get("call_id"), "role": c["role"], "doctor_id": c.get("doctor_id"),
                      "pass_no": c.get("pass_no"), "model": c.get("model"), "prompt_hash": c.get("prompt_hash"),
                      "prompt_version": c.get("prompt_version"), "tokens_in": c.get("tokens_in"),
                      "tokens_out": c.get("tokens_out"), "cached_tokens": c.get("cached_tokens"),
                      "latency": c.get("latency_ms"), "cache_hit": bool(c.get("cache_hit"))} for c in calls]
        rec.budget = bud.snapshot()
        rec.budget["monitors"] = aggregate(loop["passes"][1:])
        out.scans = scan_run(store, cfg, run_id)
        reasons = review_reasons(plan_d, cfg.delivery, mode=track["mode"])
        if bud.degraded or loop["degraded"]:
            rec.status = "degraded"
            rec.degraded_reasons = [f"{s['step']}: {s['reason']}" for s in bud.skipped] or [f"loop stop: {loop['stop']}"]
        else:
            rec.status = "awaiting_review" if reasons else "delivered"
        rec.review = {"required": bool(reasons), "reasons": reasons, "stop": loop["stop"]}
        store.save_run(rec)
        return out

    # ------------------------------------------------------------------ trigger-driven runs

    def poll(self, now: datetime | None = None, **kw) -> list[RunOutcome]:
        """Poll Part 1 events; run once per person whose quiet window has passed."""
        return [self.run(r.person_id, trigger=r.trigger, focus=r.focus, **kw) for r in self.trigger.poll(now)]

    def run_request(self, req: RunRequest, **kw) -> RunOutcome:
        return self.run(req.person_id, trigger=req.trigger, focus=req.focus, **kw)
