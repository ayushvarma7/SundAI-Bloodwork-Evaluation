"""Part 1 change R1 and write-back FB1-FB5: clinician_review documents are mapped deterministically into
clinician_assessment facts (evidence-eligible), rule-outs, and corrections; plans go back as inferred facts."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from accum.factory import build_fact
from accum.models import FactKind, now_utc
from accum.part2_api import Part2API
from accum.pipeline import commit
from act.contracts import HypothesisDecision, ItemDecision, ReviewDecision
from act.feedback import writeback

PID = "SYN-R1"
T0 = datetime(2026, 10, 2, 9, 0, tzinfo=timezone.utc)
DECIDED = datetime(2026, 11, 20, 15, 0, tzinfo=timezone.utc)


def _seed(ctx):
    doc, _ = ctx.rawstore.put("HbA1c 7.4 % [ref 4.0-5.6]", patient_id=PID, doc_type="lab_report", authored_at=T0,
                              authored_precision="day", source="synthetic", synthetic=True, licence="synthetic",
                              received_at=T0)
    f = build_fact(patient_id=PID, concept_id="c.hba1c", kind="measurement", assertion="present", value=57.4,
                   unit="mmol/mol", original_value="7.4", original_unit="%", reference_range="4.0-5.6 %",
                   valid_from=T0, valid_precision="day", recorded_at=T0, doc_id=doc.doc_id, extractor="fixture",
                   run_id="r0", label_role="input", schema_version=ctx.registry.version)
    commit(ctx, doc, [f], at=T0)
    return f


def _plan(fact_alias_hyp="h1"):
    return {
        "run_id": "r-test", "pass_no": 1,
        "entries": [
            {"entry_id": "e1", "label": "panel", "rule_items": [], "conflicts": [], "flags": [],
             "panel_items": [{"key": "test:hba1c", "action_type": "repeat_test", "target": "hba1c", "priority": "high",
                              "retest_days": 84, "why": "confirm", "cites": ["f1"], "person_text": "Repeat the test.",
                              "supporters": [["generalist", "a1"]]}]},
            {"entry_id": "e2", "label": "panel", "rule_items": [], "conflicts": [], "flags": [],
             "panel_items": [{"key": "lifestyle:sleep", "action_type": "lifestyle", "target": "sleep",
                              "priority": "routine", "retest_days": None, "why": "x", "cites": ["card:screen-aha-le8"],
                              "person_text": "Sleep well."}]},
        ],
        "hypotheses": [{"hid": fact_alias_hyp, "key": "hyp:hypermobility", "name": "hypermobility spectrum disorder",
                        "codes": {"hpo": ["HP:0001382"], "icd10": None}, "bucket": "consider", "for": ["f1"]}],
    }


def _decision(**kw):
    base = dict(run_id="r-test", reviewer_id="dr-test", decided_at=DECIDED,
                items=[ItemDecision(entry_id="e1", decision="accept"),
                       ItemDecision(entry_id="e2", decision="reject", reason="not relevant now")],
                hypotheses=[HypothesisDecision(hid="h1", decision="rule_out", reason="exam normal", reopen_after_days=180)])
    base.update(kw)
    return ReviewDecision(**base)


@pytest.mark.unit
def test_r1_assessment_is_evidence_hypothesis_is_not(mem_ctx):
    ctx = mem_ctx
    api = Part2API(ctx)
    f = _seed(ctx)
    snap = {"person_id": PID, "fact_alias": {"f1": f.fact_id}}
    hyp_id = api.write_inferred(PID, "hypothesis", {"text": "something"}, [f.fact_id], "r-test")
    res = writeback.submit_review(api, ctx, _decision(), _plan(), snap)
    assert res.facts_written
    ev = ctx.views.evidence_view("as_known_at", PID, now_utc())
    kinds = {v.fact.kind for v in ev}
    ids = {v.fact.fact_id for v in ev}
    assert FactKind.CLINICIAN_ASSESSMENT in kinds
    assert hyp_id not in ids
    assessments = [v.fact for v in ev if v.fact.kind == FactKind.CLINICIAN_ASSESSMENT]
    assert {a.value["decision"] for a in assessments} == {"accept", "reject", "rule_out"}
    assert all(a.label_role.value == "clinician_action" and a.provenance.extractor == "clinician_review_mapper@1"
               for a in assessments)
    ro = [v.fact for v in ev if v.fact.concept_id == "c.condition"]
    assert len(ro) == 1 and ro[0].assertion == "absent" and ro[0].kind == FactKind.STATE
    assert ro[0].attributes["ruled_out_by_clinician"] is True
    assert ro[0].attributes["reopen_after"] == "2027-05-19"
    assert ro[0].value == {"name": "hypermobility spectrum disorder"}


@pytest.mark.unit
def test_r1_events_carry_doc_type_and_kind(mem_ctx):
    ctx = mem_ctx
    api = Part2API(ctx)
    f = _seed(ctx)
    last = ctx.outbox.last_id()
    writeback.submit_review(api, ctx, _decision(), _plan(), {"person_id": PID, "fact_alias": {"f1": f.fact_id}})
    evs = ctx.outbox.poll(last)
    assert evs
    assert all(e.payload.get("doc_type") == "clinician_review" and e.payload.get("source") == "clinician_review"
               for e in evs if e.type == "new_fact")
    assert {e.payload["kind"] for e in evs if e.type == "new_fact"} == {"clinician_assessment", "state"}


@pytest.mark.unit
def test_r1_review_is_idempotent(mem_ctx):
    ctx = mem_ctx
    api = Part2API(ctx)
    f = _seed(ctx)
    snap = {"person_id": PID, "fact_alias": {"f1": f.fact_id}}
    writeback.submit_review(api, ctx, _decision(), _plan(), snap)
    n = len(ctx.factstore.versions(PID))
    res = writeback.submit_review(api, ctx, _decision(), _plan(), snap)
    assert res.duplicate and len(ctx.factstore.versions(PID)) == n


@pytest.mark.unit
def test_fb4_wrong_value_supersedes_and_corrects(mem_ctx):
    ctx = mem_ctx
    api = Part2API(ctx)
    f = _seed(ctx)
    snap = {"person_id": PID, "fact_alias": {"f1": f.fact_id}}
    last = ctx.outbox.last_id()
    d = _decision(items=[], hypotheses=[], fact_corrections=[{"fact_id": "f1", "kind": "wrong_value",
                                                              "correct_value": 6.4, "unit": "%"}])
    res = writeback.submit_review(api, ctx, d, _plan(), snap)
    assert f.fact_id in res.facts_superseded
    ev = ctx.views.evidence_view("as_known_at", PID, now_utc())
    hba1c = [v.fact for v in ev if v.fact.concept_id == "c.hba1c"]
    assert len(hba1c) == 1 and hba1c[0].fact_id != f.fact_id
    assert hba1c[0].attributes["corrects"] == f.fact_id
    assert hba1c[0].unit == "mmol/mol" and abs(hba1c[0].value - (6.4 - 2.15) * 10.929) < 0.01
    assert hba1c[0].original_value == "6.4" and hba1c[0].original_unit == "%"
    assert hba1c[0].valid_from == f.valid_from and hba1c[0].reference_range == f.reference_range
    sup = [e for e in ctx.outbox.poll(last) if e.type == "superseded_fact"]
    assert sup and sup[0].fact_id == f.fact_id and sup[0].payload["doc_type"] == "clinician_review"
    assert sup[0].payload["kind"] == "measurement"


@pytest.mark.unit
def test_fb4_entered_in_error_retracts_only(mem_ctx):
    ctx = mem_ctx
    api = Part2API(ctx)
    f = _seed(ctx)
    d = _decision(items=[], hypotheses=[], fact_corrections=[{"fact_id": f.fact_id, "kind": "entered_in_error"}])
    writeback.submit_review(api, ctx, d, _plan(), {"person_id": PID, "fact_alias": {"f1": f.fact_id}})
    ev = ctx.views.evidence_view("as_known_at", PID, now_utc())
    assert not [v for v in ev if v.fact.concept_id == "c.hba1c"]
    # the old belief is still there in system time before the correction
    before = ctx.views.evidence_view("as_known_at", PID, DECIDED.replace(day=1))
    assert [v for v in before if v.fact.fact_id == f.fact_id]


@pytest.mark.unit
def test_fb1_write_back_plan_and_hypothesis(mem_ctx):
    ctx = mem_ctx
    api = Part2API(ctx)
    f = _seed(ctx)
    snap = {"person_id": PID, "fact_alias": {"f1": f.fact_id}}
    written, skipped = writeback.write_back_detailed(api, ctx, _plan(), snap, "r-test")
    assert len(written) == 2                       # e1 plan + h1 hypothesis
    assert [s["ref"] for s in skipped] == ["e2"]   # card-only citation: no evidence fact
    facts = {x.fact_id: x for x in ctx.factstore.versions(PID)}
    kinds = sorted(facts[w].kind.value for w in written)
    assert kinds == ["hypothesis", "plan"]
    assert all(facts[w].provenance.cites == [f.fact_id] for w in written)
    ev_ids = {v.fact.fact_id for v in ctx.views.evidence_view("as_known_at", PID, now_utc())}
    assert not set(written) & ev_ids               # inferred is never evidence (Q5)
    assert writeback.write_back(api, ctx, _plan(), snap, "r-test2")


@pytest.mark.unit
def test_fb1_rule_items_cite_their_inputs(mem_ctx):
    ctx = mem_ctx
    api = Part2API(ctx)
    f = _seed(ctx)
    plan = {"entries": [{"entry_id": "e9", "label": "guideline", "panel_items": [], "rule_items": [{
        "rule": {"rule_id": "DM_RANGE_A1C", "action_types": ["repeat_test"], "tests": ["hba1c"], "priority": "high",
                 "retest_days": 21, "action_text_doctor": "Repeat HbA1c"},
        "inputs": {"hba1c": {"fact_ids": [f.fact_id]}, "fpg": {"fact_ids": []}}}]}], "hypotheses": []}
    written = writeback.write_back(api, ctx, plan, {"person_id": PID, "fact_alias": {}}, "r-x")
    fact = next(x for x in ctx.factstore.versions(PID) if x.fact_id == written[0])
    assert fact.value["rule_ids"] == ["DM_RANGE_A1C"] and fact.provenance.cites == [f.fact_id]


@pytest.mark.unit
def test_fb5_added_findings_pending_without_llm(mem_ctx, monkeypatch):
    from accum.llm_cache import LLMUnavailable

    ctx = mem_ctx
    api = Part2API(ctx)

    def boom(*a, **k):
        raise LLMUnavailable("no key")

    monkeypatch.setattr(api, "ingest_document", boom)
    d = _decision(added_facts=[{"text": "Beighton score 7/9 on examination"}])
    out = writeback.submit_added_findings(api, d, PID)
    assert out["pending"] and ctx.rawstore.get(out["doc_id"]).doc_type == "clinician_note"
    assert writeback.submit_added_findings(api, _decision(), PID) is None


@pytest.mark.graph
def test_r1_on_graph(ctx):
    api = Part2API(ctx)
    f = _seed(ctx)
    writeback.submit_review(api, ctx, _decision(), _plan(), {"person_id": PID, "fact_alias": {"f1": f.fact_id}})
    ev = ctx.views.evidence_view("as_known_at", PID, now_utc())
    assert any(v.fact.kind == FactKind.CLINICIAN_ASSESSMENT for v in ev)
    assert any(v.fact.concept_id == "c.condition" and v.fact.assertion == "absent" for v in ev)
