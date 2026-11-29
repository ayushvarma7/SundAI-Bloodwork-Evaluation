"""Review decisions (designdoc2 P2-13, 5.13) and their routing into the feedback channels (P2-14 FB2-FB10).

No Streamlit here: the review pages collect widget state into a plain dict, and this module turns it into a
validated ReviewDecision and submits it:

    store.add_review                      the ReviewDecision itself (append-only run store)
    writeback.submit_review               FB2-FB4: one `clinician_review` raw document, mapped deterministically
    writeback.submit_added_findings       FB5: a `clinician_note` document through normal Part 1 extraction
    review_feedback.record_review         FB6: clinician field requests -> NeedTracker votes (activated at once)
                                          FB7: clinician-added actions with unknown targets / action types
                                          FB9: accepted panel-only items recorded for candidate rules
    rule_candidates                       FB8: clinician rule flags -> applicability_flags.csv
    card_feedback                         FB10: card relevance, clinician-proposed cards (status: proposed)

Also: workspace helpers shared by the pages, the person-view preview (what the person will see), citation lookup
(the Part 1 provenance drawer, as data) and a demo seed (SYN-001 on the scripted fake model).
"""
from __future__ import annotations

import html
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from accum.models import now_utc, utc
from accum.part2_api import Part2API
from act.contracts import ConsolidatedPlan, HypothesisDecision, ItemDecision, ReviewDecision, RunRecord
from act.review.delivery import review_reasons

ITEM_DECISIONS = ("accept", "edit", "reject", "defer")
HYP_DECISIONS = ("keep_open", "confirm", "rule_out")
LABELS = ("guideline+panel", "guideline", "panel", "tracks_disagree")
PERSON_SECTIONS = (("going_well", "Going well"), ("watching", "Watching"), ("work_on", "Work on"),
                   ("needs_a_doctor", "Needs a doctor"), ("retest", "Retest"))
CORRECTION_KINDS = ("entered_in_error", "wrong_value")


# ----------------------------------------------------------------------------------------------- workspace


@dataclass
class Workspace:
    """A Part 1 context plus the Part 2 run store and feedback stores under one work directory."""
    ctx: Any
    cfg: Any
    workdir: Path
    store: Any
    api: Part2API
    _cache: dict = field(default_factory=dict)

    @property
    def export_dir(self) -> Path:
        return self.workdir / "exports" / "feedback"

    @property
    def proposed_cards_dir(self) -> Path:
        return self.export_dir / "proposed_cards"

    def _get(self, name: str, factory):
        if name not in self._cache:
            self._cache[name] = factory()
        return self._cache[name]

    @property
    def vocab(self):
        from act.feedback.vocab_registry import VocabRegistry
        return self._get("vocab", lambda: VocabRegistry(self.workdir / "vocab.sqlite"))

    @property
    def card_feedback(self):
        from act.feedback.card_feedback import CardFeedback
        return self._get("cards", lambda: CardFeedback(self.workdir / "card_feedback.sqlite"))

    @property
    def needs(self):
        from act.feedback.needs import NeedTracker
        return self._get("needs", lambda: NeedTracker(self.workdir / "needs.sqlite"))

    @property
    def candidates(self):
        from act.feedback.rule_candidates import CandidateTracker
        return self._get("candidates", lambda: CandidateTracker(self.workdir / "candidates.sqlite"))


def default_config(workdir: str | Path | None = None):
    """Production config (the rules team's binding) unless ACT_RULES_DIR / ACT_VARIABLES / ACT_CONFIG_DIR say
    otherwise. Active vocabulary proposals from the workspace registry are merged in."""
    from act.config_loader import load_config
    from act.feedback.vocab_registry import VocabRegistry

    reg = None
    if workdir:
        Path(workdir).mkdir(parents=True, exist_ok=True)
        reg = VocabRegistry(Path(workdir) / "vocab.sqlite")
    return load_config(os.environ.get("ACT_CONFIG_DIR") or None, rules_dir=os.environ.get("ACT_RULES_DIR") or None,
                       variables_path=os.environ.get("ACT_VARIABLES") or None, vocab_registry=reg)


def default_workdir(ctx) -> Path:
    return Path(os.environ.get("ACT_WORKDIR") or Path(ctx.workspace) / "part2")


def open_workspace(ctx, cfg=None, workdir: str | Path | None = None, store=None) -> Workspace:
    from act.run.record import RunStore

    wd = Path(workdir) if workdir else default_workdir(ctx)
    wd.mkdir(parents=True, exist_ok=True)
    cfg = cfg or default_config(wd)
    return Workspace(ctx=ctx, cfg=cfg, workdir=wd, store=store or RunStore(wd / "runs.sqlite"), api=Part2API(ctx))


# ----------------------------------------------------------------------------------------------- loading a run


@dataclass
class RunView:
    record: dict
    plan: ConsolidatedPlan | None
    plan_dict: dict | None
    snapshot: dict
    snapshots: list[dict]
    pass0: dict
    consolidated: list[dict]
    reviews: list[dict]

    @property
    def run_id(self) -> str:
        return self.record["run_id"]

    @property
    def person_id(self) -> str:
        return self.record["person_id"]


def run_choices(store, person_id: str | None = None) -> list[dict]:
    """Runs newest first."""
    return list(reversed(store.runs(person_id)))


def load_run(store, run_id: str) -> RunView | None:
    rec = store.run(run_id)
    if rec is None:
        return None
    plan_d = store.plan(rec["final_plan_id"]) if rec.get("final_plan_id") else None
    if plan_d is None:
        cons = store.plans(run_id, "consolidated")
        plan_d = cons[-1]["body"] if cons else None
    snaps = [s for s in (store.snapshot(sid) for sid in rec.get("snapshots", [])) if s]
    pass0 = {}
    for kind in ("rule_plan", "panel_plan"):
        ps = store.plans(run_id, kind)
        pass0[kind] = ps[0]["body"] if ps else None
    return RunView(record=rec, plan=ConsolidatedPlan.model_validate(plan_d) if plan_d else None, plan_dict=plan_d,
                   snapshot=snaps[-1] if snaps else {"person_id": rec["person_id"], "fact_alias": {}},
                   snapshots=snaps, pass0=pass0, consolidated=store.plans(run_id, "consolidated"),
                   reviews=store.reviews(run_id))


def merged_alias(rv: RunView) -> dict[str, str]:
    """Prompt aliases (f1, f2, ...) -> Part 1 fact ids, across the run's snapshot lineage (last one wins)."""
    out: dict[str, str] = {}
    for s in rv.snapshots:
        out.update(s.get("fact_alias") or {})
    return out


# ----------------------------------------------------------------------------------------------- citations


def resolve_fact(ctx, person_id: str, cite: str, alias: dict[str, str] | None = None) -> dict | None:
    """A citation (prompt alias or Part 1 fact id) -> the fact and its source span (Part 1 provenance drawer)."""
    if not cite or str(cite).startswith("card:"):
        return None
    fid = (alias or {}).get(cite, cite)
    versions = ctx.factstore.find(person_id, fid) or ctx.factstore.find_any(fid, patient_hint=person_id)
    if not versions:
        return {"cite": cite, "fact_id": fid, "found": False}
    f = sorted(versions, key=lambda v: v.version)[-1]
    concept = ctx.registry.get(f.concept_id)
    out = {"cite": cite, "fact_id": f.fact_id, "found": True, "concept": concept.name if concept else f.concept_id,
           "concept_id": f.concept_id, "value": f.value, "unit": f.unit, "assertion": f.assertion,
           "kind": f.kind.value, "valid_from": str(f.valid_from) if f.valid_from else None,
           "valid_to": str(f.valid_to) if f.valid_to else None, "recorded_at": str(f.recorded_at),
           "provenance": f.provenance.model_dump(mode="json"), "doc": None, "html": None}
    doc = ctx.rawstore.get(f.provenance.doc_id) if f.provenance.doc_id else None
    if doc:
        text = ctx.rawstore.text(doc.doc_id)
        out["doc"] = {"doc_id": doc.doc_id, "doc_type": doc.doc_type, "authored_at": str(doc.authored_at),
                      "received_at": str(doc.received_at), "source": doc.source}
        if f.provenance.span:
            a, b = f.provenance.span
            out["html"] = html.escape(text[:a]) + "<mark>" + html.escape(text[a:b]) + "</mark>" + html.escape(text[b:])
        else:
            out["html"] = html.escape(text)
    return out


def card_text(cfg, cite: str) -> dict | None:
    if not str(cite).startswith("card:"):
        return None
    cid = cite[5:]
    c = (cfg.cards or {}).get(cid)
    return {"card_id": cid, **(c if isinstance(c, dict) else {"text": str(c)})} if c else {"card_id": cid}


# ----------------------------------------------------------------------------------------------- decisions


def empty_state() -> dict:
    return {"items": {}, "hypotheses": {}, "fact_corrections": [], "added_facts": [], "field_requests": [],
            "rule_flags": [], "card_feedback": [], "added_actions": [], "release_to_person": False}


def hypothesis_ids(plan: dict) -> list[str]:
    return [h.get("hid") or h.get("key") for h in plan.get("hypotheses", []) if h.get("hid") or h.get("key")]


def validate_state(plan: dict, state: dict) -> dict[str, str]:
    """Inline errors keyed by the UI element they belong to: `item:<entry_id>`, `hyp:<hid>`, `<section>:<i>`."""
    errs: dict[str, str] = {}
    entries = {e["entry_id"] for e in plan.get("entries", [])}
    for eid, d in (state.get("items") or {}).items():
        dec = d.get("decision")
        if eid not in entries:
            errs[f"item:{eid}"] = f"unknown entry {eid}"
        elif dec not in ITEM_DECISIONS:
            errs[f"item:{eid}"] = f"choose one of {', '.join(ITEM_DECISIONS)}"
        elif dec == "reject" and not (d.get("reason") or "").strip():
            errs[f"item:{eid}"] = "A reason is required to reject this item."
        elif dec == "edit" and not _clean_edits(d.get("edits")):
            errs[f"item:{eid}"] = "Edit needs at least one change (priority, retest days or text)."
    for hid, d in (state.get("hypotheses") or {}).items():
        if d.get("decision") not in HYP_DECISIONS:
            errs[f"hyp:{hid}"] = f"choose one of {', '.join(HYP_DECISIONS)}"
        elif d.get("reopen_after_days") not in (None, "") and int(d["reopen_after_days"]) < 0:
            errs[f"hyp:{hid}"] = "Reopen-after days must be zero or more."
    for i, c in enumerate(state.get("fact_corrections") or []):
        if not c.get("fact_id"):
            errs[f"fact_corrections:{i}"] = "Pick the fact to correct."
        elif c.get("kind") not in CORRECTION_KINDS:
            errs[f"fact_corrections:{i}"] = f"Correction kind must be one of {CORRECTION_KINDS}."
        elif c["kind"] == "wrong_value" and c.get("correct_value") in (None, ""):
            errs[f"fact_corrections:{i}"] = "A wrong-value correction needs the correct value."
    for i, f in enumerate(state.get("added_facts") or []):
        if not (f.get("text") or f.get("concept")):
            errs[f"added_facts:{i}"] = "Describe the finding."
    for i, r in enumerate(state.get("field_requests") or []):
        if not (r.get("field") or "").strip() or not (r.get("description") or "").strip():
            errs[f"field_requests:{i}"] = "A field request needs a field name and a description."
    for i, r in enumerate(state.get("rule_flags") or []):
        if not r.get("rule_id") or not (r.get("reason") or "").strip():
            errs[f"rule_flags:{i}"] = "A rule flag needs the rule and a reason."
    for i, c in enumerate(state.get("card_feedback") or []):
        pc = c.get("proposed_card")
        if pc:
            miss = [k for k in ("card_id", "domain", "text", "source") if not pc.get(k)]
            if miss:
                errs[f"card_feedback:{i}"] = f"A proposed card needs {', '.join(miss)}."
        elif not c.get("card_id"):
            errs[f"card_feedback:{i}"] = "Pick the card."
    for i, a in enumerate(state.get("added_actions") or []):
        if not a.get("action_type") or not a.get("target"):
            errs[f"added_actions:{i}"] = "An added action needs an action type and a target."
    return errs


def _clean_edits(edits: dict | None) -> dict:
    out = {}
    for k, v in (edits or {}).items():
        if k in ("priority", "retest_days", "text") and v not in (None, ""):
            out[k] = int(v) if k == "retest_days" else v
    return out


def build_decision(run_id: str, reviewer_id: str, plan: dict, state: dict,
                   decided_at: datetime | None = None) -> tuple[ReviewDecision | None, dict[str, str]]:
    """UI state -> a validated ReviewDecision, or (None, inline errors)."""
    errs = validate_state(plan, state)
    if not (reviewer_id or "").strip():
        errs["reviewer"] = "Reviewer id is required."
    if errs:
        return None, errs
    items = []
    for e in plan.get("entries", []):
        d = (state.get("items") or {}).get(e["entry_id"])
        if not d:
            continue
        items.append(ItemDecision(entry_id=e["entry_id"], decision=d["decision"],
                                  edits=_clean_edits(d.get("edits")) if d["decision"] == "edit" else None,
                                  reason=(d.get("reason") or "").strip() or None))
    hyps = []
    for hid in hypothesis_ids(plan):
        d = (state.get("hypotheses") or {}).get(hid)
        if not d:
            continue
        reopen = d.get("reopen_after_days")
        hyps.append(HypothesisDecision(hid=hid, decision=d["decision"], reason=(d.get("reason") or "").strip() or None,
                                       reopen_after_days=int(reopen) if d["decision"] == "rule_out" and reopen not in
                                       (None, "", 0) else None))
    dec = ReviewDecision(
        run_id=run_id, reviewer_id=reviewer_id.strip(), items=items, hypotheses=hyps,
        fact_corrections=[dict(c) for c in state.get("fact_corrections") or []],
        added_facts=[dict(f) for f in state.get("added_facts") or []],
        field_requests=[dict(r) for r in state.get("field_requests") or []],
        rule_flags=[dict(r) for r in state.get("rule_flags") or []],
        card_feedback=[dict(c) for c in state.get("card_feedback") or []],
        added_actions=[dict(a) for a in state.get("added_actions") or []],
        release_to_person=bool(state.get("release_to_person")), decided_at=decided_at or now_utc())
    more = dec.check()
    if more:
        return None, {f"item:{m.split()[2]}": m for m in more}
    return dec, {}


# ----------------------------------------------------------------------------------------------- submit


@dataclass
class SubmitResult:
    review_id: int
    review_doc_id: str
    ingest: Any
    added_findings: dict | None = None
    field_requests: list[dict] = field(default_factory=list)
    vocab_proposals: list[int] = field(default_factory=list)
    flags_file: str | None = None
    card_feedback: int = 0
    proposed_cards: list[str] = field(default_factory=list)
    candidates_recorded: list[str] = field(default_factory=list)
    status: str = "awaiting_review"
    errors: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {"review_id": self.review_id, "clinician_review_doc": self.review_doc_id,
                "facts_written": len(getattr(self.ingest, "facts_written", []) or []),
                "facts_superseded": len(getattr(self.ingest, "facts_superseded", []) or []),
                "added_findings": (self.added_findings or {}).get("doc_id"),
                "field_requests": self.field_requests, "vocab_proposals": self.vocab_proposals,
                "applicability_flags": self.flags_file, "card_feedback": self.card_feedback,
                "proposed_cards": self.proposed_cards, "candidate_items": self.candidates_recorded,
                "run_status": self.status, "errors": self.errors}


def submit(ws: Workspace, rv: RunView, decision: ReviewDecision) -> SubmitResult:
    """Write the decision and route every part of it to its feedback channel. Raises ValueError if invalid."""
    errs = decision.check()
    if errs:
        raise ValueError("; ".join(errs))
    if rv.plan_dict is None:
        raise ValueError(f"run {rv.run_id} has no plan to review")
    from act.feedback import rule_candidates, writeback
    from act.feedback.review_feedback import record_review
    from act.feedback.card_feedback import propose_card

    plan, snap, person = rv.plan_dict, dict(rv.snapshot), rv.person_id
    snap["fact_alias"] = merged_alias(rv)
    review_id = ws.store.add_review(rv.run_id, decision.model_dump(mode="json"))
    ingest = writeback.submit_review(ws.api, ws.ctx, decision, plan, snap)          # FB2-FB4
    res = SubmitResult(review_id=review_id, review_doc_id=ingest.doc_id, ingest=ingest)
    res.added_findings = writeback.submit_added_findings(ws.api, decision, person)  # FB5
    who = f"clinician:{decision.reviewer_id}"
    # FB6 (clinician field requests -> NeedTracker votes), FB7 (added actions -> vocabulary proposals),
    # FB9 (accepted panel-only entries -> candidate tracker): the shared deterministic glue
    fb = record_review(decision, plan, snap, cfg=ws.cfg, needs=ws.needs, vocab=ws.vocab, candidates=ws.candidates)
    res.vocab_proposals = list(fb.get("vocab_proposals") or [])
    res.candidates_recorded = list(fb.get("candidates") or [])
    if fb.get("field_requests"):
        # clinician requests need no vote threshold: activate now (registry add; backfill is queued)
        try:
            done = ws.needs.activate_due(ws.api, int(ws.cfg.loop.get("min_need_votes", 2)), wait_seconds=None,
                                         patients=[person])
        except Exception as ex:  # noqa: BLE001 - reported, the rest of the review still lands
            done = []
            res.errors.append(f"field request activation: {ex}")
        res.field_requests = [{"field": f, **next(({"concept_id": d.get("concept_id"),
                                                   "status": d.get("registry_status")} for d in done
                                                  if d["field"] == f.lower().replace(" ", "_")), {})}
                              for f in fb["field_requests"]]
    if decision.rule_flags:                                                         # FB8
        rows = [{"rule_id": f["rule_id"], "run_id": rv.run_id, "person_id": person, "reason": f.get("reason", ""),
                 "cites": f.get("cites", []), "source": "clinician"} for f in decision.rule_flags]
        res.flags_file = str(rule_candidates.export_applicability_flags(
            ws.export_dir, rows, utc(decision.decided_at).date().isoformat()))
    for c in decision.card_feedback:                                                # FB10
        if c.get("proposed_card"):
            res.proposed_cards.append(str(propose_card(c["proposed_card"], who, ws.proposed_cards_dir)))
        else:
            ws.card_feedback.record(c["card_id"], rv.run_id, bool(c.get("relevant", True)), c.get("note"))
            res.card_feedback += 1
    rec = RunRecord.model_validate(rv.record)
    rec.review = {**(rec.review or {}), "reviewed": True, "review_id": review_id,
                  "reviewer_id": decision.reviewer_id, "release_to_person": decision.release_to_person}
    if rec.status in ("awaiting_review", "delivered"):
        rec.status = "delivered" if decision.release_to_person else "awaiting_review"
    ws.store.save_run(rec)
    res.status = rec.status
    return res


# ----------------------------------------------------------------------------------------------- person view


def person_preview(plan: ConsolidatedPlan | dict, cfg, state: dict | None = None) -> dict[str, list[str]]:
    """Exactly what the person would see, in the five wellness sections. Rule items in action_text_patient
    (verbatim), panel items in person_text. Never doctor text, rule ids, support counts or hypotheses.
    With review state: rejected and deferred entries are left out; an edit's text replaces a panel-only entry's
    person text (rule text is never changed)."""
    from act.consolidate.render import person_view

    if isinstance(plan, dict):
        plan = ConsolidatedPlan.model_validate(plan)
    items = (state or {}).get("items") or {}
    keep = [e for e in plan.entries if (items.get(e.entry_id) or {}).get("decision") not in ("reject", "defer")]
    edited = {}
    for e in keep:
        d = items.get(e.entry_id) or {}
        txt = _clean_edits(d.get("edits")).get("text") if d.get("decision") == "edit" else None
        if txt and not e.rule_items:
            edited[e.entry_id] = txt
    view_plan = plan.model_copy(update={"entries": keep, "hypotheses": []})
    pv = person_view(view_plan, cfg)
    out: dict[str, list[str]] = {k: [] for k, _ in PERSON_SECTIONS}
    for k in ("going_well", "watching", "work_on"):
        out[k] += list(pv["wellness"].get(k) or [])
    by_entry = {e.entry_id: e for e in keep}
    texts = [(it["section"], it["text"]) for it in pv["items"]]
    # replace edited panel-only entries' text
    for eid, txt in edited.items():
        e = by_entry[eid]
        olds = {p.get("person_text") for p in e.panel_items}
        texts = [(s, txt if t in olds else t) for s, t in texts]
    for sec, t in texts:
        sec = sec if sec in out else "needs_a_doctor"
        if t not in out[sec]:
            out[sec].append(t)
    return out


def forbidden_person_strings(plan: ConsolidatedPlan | dict) -> list[str]:
    """Strings that must never reach the person view: doctor text, rule ids, support counts, hypotheses."""
    if isinstance(plan, dict):
        plan = ConsolidatedPlan.model_validate(plan)
    bad = []
    for e in plan.entries:
        for fr in e.rule_items:
            bad += [fr.rule["action_text_doctor"], fr.rule["rule_id"]]
        for p in e.panel_items:
            if p.get("why"):
                bad.append(p["why"])
            bad.append(f"{p.get('support', 0)} of {p.get('of', 0)} doctors")
    for h in plan.hypotheses:
        bad += [x for x in (h.get("name"), h.get("why")) if x]
    return [b for b in bad if b]


# ----------------------------------------------------------------------------------------------- delivery


def delivery_status(ws: Workspace, rv: RunView) -> dict:
    reasons = review_reasons(rv.plan_dict or {}, ws.cfg.delivery, cfg=ws.cfg)
    released = any(r["body"].get("release_to_person") for r in rv.reviews)
    return {"review_required": bool(reasons), "reasons": reasons, "reviewed": bool(rv.reviews),
            "releasable": (not reasons) or released}


# ----------------------------------------------------------------------------------------------- demo seed

DEMO_PERSON = "SYN-001"
DEMO_SCRIPT = {"rules": [{"match": {"role": "doctor"}, "respond": {
    "draft_nonce": "${nonce}", "doctor_id": "${doctor_id}",
    "hypotheses": [{"hid": "h1", "name": "suboptimal glycaemic control on metformin",
                    "codes": {"hpo": [], "icd10": None}, "bucket": "consider", "for": ["${f:c.hba1c}"],
                    "against": [], "cant_miss": False, "why": "HbA1c 7.4% despite metformin 1000 mg"}],
    "actions": [
        {"aid": "a1", "action_type": "repeat_test", "target": "hba1c", "target_detail": None, "priority": "high",
         "retest_days": 90, "why": "HbA1c above goal on metformin; recheck after the dose change",
         "cites": ["${f:c.hba1c}"], "supports": ["h1"]},
        {"aid": "a2", "action_type": "lifestyle", "target": "exercise", "target_detail": None, "priority": "routine",
         "retest_days": None, "why": "regular activity improves glycaemic control", "cites": ["${f:c.hba1c}"],
         "supports": []},
        {"aid": "a3", "action_type": "no_action", "target": "uacr", "target_detail": None, "priority": "routine",
         "retest_days": None, "why": "kidney screening not indicated from this record", "cites": ["${f:c.hba1c}"],
         "supports": []}],
    "needs": [], "blind_spots": [],
    "wellness": {"going_well": [{"text": "No rash after travel to a tick area.", "cites": ["${f:c.rash}"]}],
                 "watching": [{"text": "LDL is slightly above the reference range.", "cites": ["${f:c.ldl_c}"]}],
                 "work_on": [{"text": "Build regular activity into the week.", "cites": ["${f:c.hba1c}"]}]}}}]}


def seed_demo(ctx, workdir: str | Path | None = None, cfg=None, llm=None, scenario: str = DEMO_PERSON) -> str:
    """Load the scenario into Part 1 (once) and run Part 2 on the scripted fake model. Returns the run id."""
    from act.llm.fake import FakeLLM
    from act.pipeline import Pipeline
    from act.scenarios import load_scenario, load_spec

    wd = Path(workdir) if workdir else default_workdir(ctx)
    spec = load_spec(scenario)
    person = spec.get("person_id") or spec.get("patient") or scenario
    if person in set(ctx.factstore.patients()) and ctx.factstore.versions(person):
        from accum.fixtures import _date
        run_at = _date(spec["run_at"])
    else:
        run_at = load_scenario(ctx, scenario)["run_at"]
    pipe = Pipeline(ctx, cfg or default_config(wd), llm or FakeLLM(DEMO_SCRIPT), workdir=wd)
    return pipe.run(person, valid_at=run_at, known_at=run_at).run_id
