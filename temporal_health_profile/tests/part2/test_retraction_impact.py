"""Retraction check (VibeCoded PR-010): recommendations and hypotheses that cite a fact retracted since the run, with
the clinician's decision about each. In-memory fact store; no keys, no network."""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from accum.factory import build_fact
from accum.models import now_utc
from accum.part2_api import Part2API
from accum.pipeline import commit
from act.contracts import HypothesisDecision, ItemDecision, ReviewDecision, RunRecord, Snapshot
from act.feedback import writeback
from act.review import retraction_impact as RI
from act.run.record import RunStore

PID = "SYN-RI"
T0 = datetime(2024, 3, 4, 9, 0, tzinfo=timezone.utc)
RUN_AT = datetime(2024, 9, 1, 9, 0, tzinfo=timezone.utc)
REVIEWED = datetime(2024, 9, 2, 9, 0, tzinfo=timezone.utc)
CLOSED = datetime(2024, 10, 1, 9, 0, tzinfo=timezone.utc)


def _fact(ctx, doc, **kw):
    base = dict(patient_id=PID, valid_precision="day", recorded_at=T0, doc_id=doc.doc_id, extractor="fixture",
                run_id="r0", label_role="input", schema_version=ctx.registry.version, valid_from=T0)
    base.update(kw)
    return build_fact(**base)


def _seed(ctx):
    doc, _ = ctx.rawstore.put("Penicillin allergy (rash). Metformin 500 mg daily. HbA1c 7.4 %.", patient_id=PID,
                              doc_type="clinic_note", authored_at=T0, authored_precision="day", source="synthetic",
                              synthetic=True, licence="synthetic", received_at=T0)
    allergy = _fact(ctx, doc, concept_id="c.allergy", kind="state", assertion="present", value="penicillin")
    met = _fact(ctx, doc, concept_id="c.medication", kind="state", assertion="present",
                value={"name": "metformin", "dose": "500 mg"})
    a1c = _fact(ctx, doc, concept_id="c.hba1c", kind="measurement", assertion="present", value=57.4,
                unit="mmol/mol", original_value="7.4", original_unit="%", reference_range="4.0-5.6 %")
    commit(ctx, doc, [allergy, met, a1c], at=T0)
    return allergy, met, a1c


PLAN = {
    "run_id": "r1", "pass_no": 1,
    "entries": [
        {"entry_id": "e1", "label": "panel", "rule_items": [], "conflicts": [], "flags": [],
         "panel_items": [{"key": "med:abx", "action_type": "medication_review", "target": "antibiotics",
                          "priority": "moderate", "why": "penicillin allergy on file", "cites": ["f1"],
                          "person_text": "Use a non-penicillin antibiotic if one is needed."}]},
        {"entry_id": "e2", "label": "guideline", "panel_items": [], "conflicts": [], "flags": [], "rule_items": [{
            "rule": {"rule_id": "DM_RANGE_A1C", "action_types": ["repeat_test"], "tests": ["hba1c"],
                     "priority": "high", "retest_days": 21, "action_text_doctor": "Repeat HbA1c"},
            "snapshot_id": "s-r1", "evaluated_at": "2024-09-01T09:00:00+00:00", "urgent": False,
            "inputs": {"hba1c": {"name": "hba1c", "value": 7.4, "unit": "%", "fact_ids": ["A1C"]}}}]},
        {"entry_id": "e3", "label": "panel", "rule_items": [], "conflicts": [], "flags": [],
         "panel_items": [{"key": "med:b12", "action_type": "order_test", "target": "vitamin_b12", "priority": "routine",
                          "why": "on metformin", "cites": ["f2"], "person_text": "Check vitamin B12."}]},
        {"entry_id": "e4", "label": "panel", "rule_items": [], "conflicts": [], "flags": [],
         "panel_items": [{"key": "lifestyle:sleep", "action_type": "lifestyle", "target": "sleep",
                          "priority": "routine", "why": "x", "cites": ["card:screen-aha-le8"],
                          "person_text": "Sleep well."}]},
    ],
    "hypotheses": [{"hid": "h1", "key": "hyp:drug_allergy", "name": "beta-lactam allergy", "bucket": "consider",
                    "for": ["f1"]}],
}


def _run(ctx, store, allergy, met, a1c, run_id="r1"):
    plan = json.loads(json.dumps(PLAN).replace('"A1C"', json.dumps(a1c.fact_id)).replace('"r1"', json.dumps(run_id)))
    snap = Snapshot(snapshot_id=f"s-{run_id}", person_id=PID, known_at=RUN_AT, valid_at=RUN_AT, slice={},
                    created_at=RUN_AT, fact_alias={"f1": allergy.fact_id, "f2": met.fact_id, "f3": a1c.fact_id})
    store.put_snapshot(snap, run_id)
    final = store.put_plan(run_id, 1, "final", plan)
    store.save_run(RunRecord(run_id=run_id, person_id=PID, trigger={"manual": ""}, snapshots=[snap.snapshot_id],
                             final_plan_id=final, status="awaiting_review", started_at=RUN_AT))
    return plan, snap.model_dump(mode="json")


def _review(run_id="r1", **kw):
    base = dict(run_id=run_id, reviewer_id="dr-a", decided_at=REVIEWED,
                items=[ItemDecision(entry_id="e1", decision="accept"),
                       ItemDecision(entry_id="e2", decision="reject", reason="repeat done elsewhere"),
                       ItemDecision(entry_id="e3", decision="accept")],
                hypotheses=[HypothesisDecision(hid="h1", decision="confirm")], release_to_person=True)
    base.update(kw)
    return ReviewDecision(**base)


def _close_metformin(ctx, met):
    """What the reconciler does when a dose ends: version 1 superseded, version 2 with an end date (not retracted)."""
    v2 = met.model_copy(update={"version": 2, "valid_to": CLOSED, "recorded_at": CLOSED})
    ctx.factstore.write_versions([v2])
    ctx.factstore.set_superseded(PID, met.fact_id, 1, CLOSED)


@pytest.fixture()
def world(mem_ctx, tmp_path):
    ctx, api = mem_ctx, Part2API(mem_ctx)
    store = RunStore(tmp_path / "runs.sqlite")
    allergy, met, a1c = _seed(ctx)
    plan, snap = _run(ctx, store, allergy, met, a1c)
    store.add_review("r1", _review().model_dump(mode="json"))
    return ctx, api, store, plan, snap, (allergy, met, a1c)


def _correct(api, ctx, store, plan, snap, corrections):
    """A later corrections-only review, through the real FB4 path; also stored in the run store."""
    d = ReviewDecision(run_id="r1", reviewer_id="dr-b", decided_at=now_utc(), fact_corrections=corrections)
    store.add_review("r1", d.model_dump(mode="json"))
    return writeback.submit_review(api, ctx, d, plan, snap)


@pytest.mark.unit
def test_nothing_retracted_nothing_reported(world):
    ctx, api, store, plan, snap, (allergy, met, a1c) = world
    _close_metformin(ctx, met)                                 # closed, still believed: not a retraction
    assert RI.retractions(ctx, PID) == {}
    assert RI.impact(ctx, store) == []
    assert RI.render_text([]) == "No recommendation or hypothesis cites a retracted fact."


@pytest.mark.unit
def test_lists_each_citing_item_with_its_decision(world):
    ctx, api, store, plan, snap, (allergy, met, a1c) = world
    _close_metformin(ctx, met)
    _correct(api, ctx, store, plan, snap, [{"fact_id": "f1", "kind": "entered_in_error"},
                                           {"fact_id": "f3", "kind": "wrong_value", "correct_value": 5.4, "unit": "%"}])
    r = RI.retractions(ctx, PID)
    assert set(r) == {allergy.fact_id, a1c.fact_id}
    assert r[allergy.fact_id].reason == "entered in error" and r[allergy.fact_id].replaced_by is None
    assert r[a1c.fact_id].reason == "corrected" and r[a1c.fact_id].replaced_by
    assert r[a1c.fact_id].value == "7.4 %" and r[a1c.fact_id].replacement_value == "5.4 %"   # as written

    got = {(f.item_kind, f.item_id): f for f in RI.impact(ctx, store, PID)}
    assert set(got) == {("entry", "e1"), ("hypothesis", "h1"), ("entry", "e2")}    # e3 (closed), e4 (card): no
    e1, h1, e2 = got["entry", "e1"], got["hypothesis", "h1"], got["entry", "e2"]
    assert e1.retraction.fact_id == allergy.fact_id and e1.cited_via == ["panel"]
    assert (e1.decision, e1.level, e1.released_to_person, e1.reviewer) == ("accept", "approved", True, "dr-a")
    assert (h1.decision, h1.level) == ("confirm", "approved")
    assert e2.retraction.fact_id == a1c.fact_id and e2.cited_via == ["rule DM_RANGE_A1C"]
    assert (e2.decision, e2.level) == ("reject", "declined")
    # the corrections-only review that came later did not erase the earlier decisions
    order = [(f.item_kind, f.item_id) for f in RI.impact(ctx, store)]
    assert order[-1] == ("entry", "e2")                        # declined sorts last
    text = RI.render_text(RI.impact(ctx, store))
    assert "[APPROVED, RELEASED TO PERSON]" in text and "entered in error" in text and "corrected, now" in text
    assert "3 finding(s): 2 approved, 0 unreviewed, 1 declined" in text


@pytest.mark.unit
def test_unreviewed_run_is_reported_as_unreviewed(mem_ctx, tmp_path):
    ctx, api = mem_ctx, Part2API(mem_ctx)
    store = RunStore(tmp_path / "runs.sqlite")
    allergy, met, a1c = _seed(ctx)
    plan, snap = _run(ctx, store, allergy, met, a1c)
    writeback.submit_review(api, ctx, ReviewDecision(run_id="other", reviewer_id="dr", decided_at=now_utc(),
                                                     fact_corrections=[{"fact_id": allergy.fact_id,
                                                                        "kind": "entered_in_error"}]), plan, snap)
    fs = RI.impact(ctx, store)
    assert {(f.item_id, f.level, f.decision) for f in fs} == {("e1", "unreviewed", None), ("h1", "unreviewed", None)}
    assert all(f.run_known_at.startswith("2024-09-01") for f in fs)


@pytest.mark.unit
def test_written_back_facts_are_matched_and_orphans_reported(world):
    ctx, api, store, plan, snap, (allergy, met, a1c) = world
    written, _ = writeback.write_back_detailed(api, ctx, plan, snap, "r1")
    orphan = api.write_inferred(PID, "plan", {"text": "Old advice", "entry_id": "e9"}, [allergy.fact_id], "r-gone")
    _correct(api, ctx, store, plan, snap, [{"fact_id": "f1", "kind": "entered_in_error"}])
    got = {(f.run_id, f.item_id): f for f in RI.impact(ctx, store, PID)}
    assert set(got) == {("r1", "e1"), ("r1", "h1"), (None, "e9")}
    assert len(got["r1", "e1"].written_back) == 1 and got["r1", "e1"].written_back[0] in written
    assert len(got["r1", "h1"].written_back) == 1
    rec_only = got[None, "e9"]
    assert rec_only.written_back == [orphan] and rec_only.level == "unreviewed"
    assert rec_only.cited_via == ["written-back fact"] and rec_only.item_text == "Old advice"


def _script():
    spec = importlib.util.spec_from_file_location(
        "retraction_impact_script", Path(__file__).resolve().parents[2] / "scripts" / "retraction_impact.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.unit
def test_syn001_end_to_end_review_flow_script_and_page(mem_ctx, tmp_path):
    """SYN-001 on the scripted fake model; a clinician approves the plan, then retracts one cited fact through the
    real review flow. The script and the review page both flag the entry."""
    from streamlit.testing.v1 import AppTest

    from act.config_loader import load_config
    from act.review import decisions as D

    cfg = load_config()
    wd = tmp_path / "p2"
    rid = D.seed_demo(mem_ctx, wd, cfg=cfg)
    ws = D.open_workspace(mem_ctx, cfg=cfg, workdir=wd)
    rv = D.load_run(ws.store, rid)
    alias = D.merged_alias(rv)
    target = None
    for e in rv.plan_dict["entries"]:
        cited = list(RI.entry_citations(e, alias))
        if cited:
            target, fid = e["entry_id"], cited[0]
            break
    assert target, "the SYN-001 demo plan cites no fact"
    state = D.empty_state()
    state["items"] = {e.entry_id: {"decision": "accept"} for e in rv.plan.entries}
    dec, errs = D.build_decision(rid, "dr-test", rv.plan_dict, state)
    assert not errs
    D.submit(ws, rv, dec)
    assert RI.impact(ws.ctx, ws.store) == []                   # nothing retracted yet

    state2 = D.empty_state()
    state2["fact_corrections"] = [{"fact_id": fid, "kind": "entered_in_error"}]
    dec2, errs2 = D.build_decision(rid, "dr-test", rv.plan_dict, state2)
    assert not errs2
    D.submit(ws, D.load_run(ws.store, rid), dec2)

    fs = RI.impact(ws.ctx, ws.store, "SYN-001")
    hit = [f for f in fs if f.item_id == target]
    assert hit and hit[0].level == "approved" and hit[0].retraction.fact_id == fid
    assert all(f.retraction.fact_id == fid for f in fs)

    mod = _script()
    assert mod.main(["--person", "SYN-001"], ws=ws) == 1       # approved findings: non-zero exit
    assert mod.main(["--person", "SYN-001", "--json"], ws=ws) == 1

    at = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "app" / "pages" / "review.py"),
                           default_timeout=60)
    at.session_state["act_ctx"] = ws.ctx
    at.session_state["act_workdir"] = str(ws.workdir)
    at.session_state["act_cfg"] = ws.cfg
    at.run()
    assert not at.exception, at.exception
    errors = "\n".join(str(e.value) for e in at.error)
    assert "RETRACTED EVIDENCE" in errors and "entered in error" in errors
    assert "reviewed: **accept**" in errors


@pytest.mark.graph
def test_on_falkordb(ctx, tmp_path):
    """The same check on the production fact store: retraction is read back from the graph's expired_at."""
    api = Part2API(ctx)
    store = RunStore(tmp_path / "runs.sqlite")
    allergy, met, a1c = _seed(ctx)
    plan, snap = _run(ctx, store, allergy, met, a1c)
    store.add_review("r1", _review().model_dump(mode="json"))
    assert RI.impact(ctx, store, PID) == []
    _correct(api, ctx, store, plan, snap, [{"fact_id": "f1", "kind": "entered_in_error"}])
    got = {(f.item_kind, f.item_id): f.level for f in RI.impact(ctx, store, PID)}
    assert got == {("entry", "e1"): "approved", ("hypothesis", "h1"): "approved"}
