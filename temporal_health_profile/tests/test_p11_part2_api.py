"""Phase 11: the Part 2 contract, exercised by a stub reasoner."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from accum.fixtures import load_patient
from accum.models import FactKind, now_utc
from accum.part2_api import Part2API
from accum.registry.store import FieldProposal
from tests.llm_helpers import KeywordStubLLM, run_or_skip
from tests.test_p09_schema import TICK


def evidence_ids(api, pid):
    return [v.fact.fact_id for v in api.get_patient_slice(pid).facts]


@pytest.mark.graph
def test_a1_slice_excludes_inferred_by_default(ctx):
    load_patient(ctx, "SYN-001")
    api = Part2API(ctx)
    cite = evidence_ids(api, "SYN-001")[0]
    hid = api.write_inferred("SYN-001", "hypothesis", {"text": "possible early Lyme disease"}, [cite], "run1")
    default = api.get_patient_slice("SYN-001")
    assert hid not in [v.fact.fact_id for v in default.facts]
    assert all(v.fact.provenance for v in default.facts)
    with_inf = api.get_patient_slice("SYN-001", include_inferred=True)
    h = [v for v in with_inf.facts if v.fact.fact_id == hid]
    assert h and h[0].fact.kind == FactKind.HYPOTHESIS


@pytest.mark.graph
def test_a2_deltas_since(ctx):
    load_patient(ctx, "SYN-001", only=["d1", "d2"])
    since = now_utc()
    load_patient(ctx, "SYN-001", only=["d6"])  # late LDL, received now
    api = Part2API(ctx)
    d = api.get_patient_slice("SYN-001", deltas_since=since).deltas
    assert [f.concept_id for f in d["added"]] == ["c.ldl_c"]
    assert all(f.recorded_at > since for f in d["added"] + d["closed"])


@pytest.mark.unit
def test_a3_gaps_unknown_with_backfill_status(mem_ctx):
    load_patient(mem_ctx, "SYN-002")
    api = Part2API(mem_ctx)
    api.request_fields([TICK], requested_by="part2", reason="test")
    gaps = api.get_gaps("SYN-002", ["c.tick_exposure", "c.travel"])
    assert [(g.concept_id, g.status) for g in gaps] == [("c.tick_exposure", "unknown"), ("c.travel", "unknown")]
    assert all(g.backfill_status in ("not_run", "complete", "incomplete") for g in gaps)


@pytest.mark.unit
def test_a4_write_inferred_citation_rules(mem_ctx):
    load_patient(mem_ctx, "SYN-001")
    api = Part2API(mem_ctx)
    cite = evidence_ids(api, "SYN-001")[0]
    hid = api.write_inferred("SYN-001", "hypothesis", {"text": "h"}, [cite], "r")
    assert mem_ctx.factstore.find("SYN-001", hid)
    with pytest.raises(ValueError, match="does not exist"):
        api.write_inferred("SYN-001", "plan", {"text": "p"}, ["f_nonexistent"], "r")
    with pytest.raises(ValueError, match="inferred"):
        api.write_inferred("SYN-001", "plan", {"text": "p"}, [hid], "r")


@pytest.mark.unit
def test_a5_no_circularity(mem_ctx):
    load_patient(mem_ctx, "SYN-001")
    api = Part2API(mem_ctx)
    hid = api.write_inferred("SYN-001", "hypothesis", {"text": "h"}, [evidence_ids(api, "SYN-001")[0]], "r")
    for view in ("current", "as_known_at"):
        args = ("SYN-001",) if view == "current" else ("SYN-001", now_utc())
        assert hid not in [v.fact.fact_id for v in mem_ctx.views.evidence_view(view, *args)]
    with pytest.raises(ValueError):
        api.write_inferred("SYN-001", "question", {"text": "q"}, [hid], "r")


def _question_answer_loop(ctx):
    load_patient(ctx, "SYN-002")
    api = Part2API(ctx)
    api.request_fields([TICK], requested_by="part2", reason="test")
    assert [g.concept_id for g in api.get_gaps("SYN-002", ["c.tick_exposure"])] == ["c.tick_exposure"]
    cite = evidence_ids(api, "SYN-002")[0]
    qid = api.write_inferred("SYN-002", "question", {"text": "Any tick bites in the last year?",
                                                     "concept_ids": ["c.tick_exposure"]}, [cite], "loop1")
    res = api.submit_document("Yes, one in May while gardening.", patient_id="SYN-002", doc_type="patient_answer",
                              authored_at=datetime(2025, 9, 1, tzinfo=timezone.utc), authored_precision="day",
                              source="patient_portal", synthetic=True, licence="synthetic", reply_to=qid)
    tick = [f for f in ctx.factstore.versions("SYN-002") if f.concept_id == "c.tick_exposure"]
    assert tick and tick[0].assertion == "present"
    doc = ctx.rawstore.get(tick[0].provenance.doc_id)
    assert doc.doc_type == "patient_answer" and doc.reply_to == qid
    assert not api.get_gaps("SYN-002", ["c.tick_exposure"])
    return res


@pytest.mark.llm
@pytest.mark.graph
def test_a6_question_answer_loop(ctx):
    run_or_skip(_question_answer_loop, ctx)


@pytest.mark.unit
def test_a6_mechanics_with_test_double(mem_ctx):
    mem_ctx.llm = KeywordStubLLM()
    _question_answer_loop(mem_ctx)


@pytest.mark.graph
def test_a7_outbox_events_in_order(ctx):
    start = ctx.outbox.last_id()
    load_patient(ctx, "SYN-001")
    Part2API(ctx).request_fields([TICK], requested_by="part2", reason="t")
    events = ctx.outbox.poll(start)
    types = {e.type for e in events}
    assert {"new_fact", "closed_fact", "superseded_fact", "schema_changed"} <= types
    assert [e.event_id for e in events] == sorted(e.event_id for e in events)
    n = ctx.outbox.count()
    load_patient(ctx, "SYN-001")  # idempotent re-ingestion
    assert ctx.outbox.count() == n


@pytest.mark.unit
def test_a8_request_fields_statuses(mem_ctx):
    api = Part2API(mem_ctx)
    res = api.request_fields([
        TICK,
        FieldProposal(name="vitamin D level", kind="measurement", description="Serum vitamin D level measured in blood.",
                      value_type={"value": "number"}),
        FieldProposal(name="race-adjusted eGFR", kind="measurement", description="eGFR with race coefficient",
                      value_type={"value": "number"}),
    ], requested_by="part2", reason="test")
    assert [r.status for r in res] == ["active", "review", "rejected"]
    assert res[2].reason
