"""Phase 10: backfill. B1-B6 run the real narrow LLM extraction (marker llm); the unit tests check the backfill
machinery with a keyword test double that is never used for metrics."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from accum.backfill import candidates, run_backfill
from accum.fixtures import load_patient
from accum.models import TimePrecision, now_utc
from accum.part2_api import Part2API
from tests.llm_helpers import KeywordStubLLM, run_or_skip
from tests.test_p09_schema import TICK


def D(*a):
    return datetime(*a, tzinfo=timezone.utc)


def setup(ctx, *patients):
    for p in patients:
        load_patient(ctx, p)
    t_before = now_utc()
    res = Part2API(ctx).request_fields([TICK], requested_by="part2:plan#212", reason="Lyme vs reactive arthritis")
    assert res[0].status == "active"
    return t_before


def ticks(ctx, pid, views=None):
    views = views if views is not None else ctx.views.as_known_at(pid, now_utc())
    return [v.fact for v in views if v.fact.concept_id == "c.tick_exposure"]


# ------------------------------------------------------------------------------------------------ LLM tests


@pytest.mark.llm
@pytest.mark.graph
def test_b1_backfill_finds_june_note(ctx):
    setup(ctx, "SYN-001")
    run_or_skip(run_backfill, ctx, "c.tick_exposure", patients=["SYN-001"])
    found = ticks(ctx, "SYN-001")
    assert len(found) == 1
    f = found[0]
    assert f.assertion == "present" and f.valid_precision == TimePrecision.APPROXIMATE
    assert D(2024, 5, 26) <= f.valid_from <= D(2024, 6, 2) and (f.valid_to is None or f.valid_to <= D(2024, 6, 3))
    assert f.recorded_at.date() == now_utc().date() and f.provenance.extractor == "backfill@1"


@pytest.mark.llm
@pytest.mark.graph
def test_b2_bitemporal_payoff(ctx):
    t_before = setup(ctx, "SYN-001")
    run_or_skip(run_backfill, ctx, "c.tick_exposure", patients=["SYN-001"])
    assert not ticks(ctx, "SYN-001", ctx.views.as_known_at("SYN-001", t_before))
    assert ticks(ctx, "SYN-001")
    assert any(f.assertion == "present" for f in ticks(ctx, "SYN-001", ctx.views.as_of("SYN-001", D(2024, 6, 5))))


@pytest.mark.llm
@pytest.mark.graph
def test_b3_no_false_absent(ctx):
    setup(ctx, "SYN-001", "SYN-002")
    run_or_skip(run_backfill, ctx, "c.tick_exposure", patients=["SYN-001", "SYN-002"])
    assert not ticks(ctx, "SYN-002")
    june = load_patient  # noqa: F841
    for f in ticks(ctx, "SYN-001"):
        assert ctx.rawstore.text(f.provenance.doc_id).lower().count("tick") > 0


@pytest.mark.llm
@pytest.mark.graph
def test_b4_explicit_absent_with_span(ctx):
    setup(ctx, "SYN-004")
    run_or_skip(run_backfill, ctx, "c.tick_exposure", patients=["SYN-004"])
    f = ticks(ctx, "SYN-004")
    assert len(f) == 1 and f[0].assertion == "absent"
    text = ctx.rawstore.text(f[0].provenance.doc_id)
    assert "tick" in text[slice(*f[0].provenance.span)].lower()


@pytest.mark.llm
@pytest.mark.graph
def test_b5_idempotent(ctx):
    setup(ctx, "SYN-001", "SYN-004")
    run_or_skip(run_backfill, ctx, "c.tick_exposure")
    n = ctx.factstore.count()
    run_or_skip(run_backfill, ctx, "c.tick_exposure")
    assert ctx.factstore.count() == n


@pytest.mark.llm
@pytest.mark.graph
def test_b6_incomplete_visible_in_gaps(ctx):
    setup(ctx, "SYN-001", "SYN-004")
    cands = candidates(ctx, ctx.registry.get("c.tick_exposure"), ["SYN-001", "SYN-004"])
    assert len(cands) >= 2
    rep = run_or_skip(run_backfill, ctx, "c.tick_exposure", patients=["SYN-001", "SYN-004"], max_docs=1)
    assert rep.incomplete and len(rep.processed) == 1
    assert ctx.outbox.count("backfill_incomplete") == 1
    skipped_pid = next(d.patient_id for d in cands[1:])
    gaps = Part2API(ctx).get_gaps(skipped_pid, ["c.tick_exposure"], include_known=True)
    assert gaps[0].backfill_status == "incomplete"


# ------------------------------------------------------------------------------------------------ mechanics (no LLM)


@pytest.mark.unit
def test_backfill_mechanics_with_test_double(mem_ctx):
    mem_ctx.llm = KeywordStubLLM()
    t_before = setup(mem_ctx, "SYN-001", "SYN-002", "SYN-004")
    rep = run_backfill(mem_ctx, "c.tick_exposure", patients=["SYN-001", "SYN-002", "SYN-004"])
    t1 = ticks(mem_ctx, "SYN-001")
    assert len(t1) == 1 and t1[0].assertion == "present" and t1[0].recorded_at >= t_before
    assert t1[0].valid_from.date().isoformat() == "2024-05-26"  # "over the weekend" before the 2024-06-02 note
    assert not ticks(mem_ctx, "SYN-002")  # silence stays unknown
    t4 = ticks(mem_ctx, "SYN-004")
    assert len(t4) == 1 and t4[0].assertion == "absent" and t4[0].provenance.span
    assert not ticks(mem_ctx, "SYN-001", mem_ctx.views.as_known_at("SYN-001", t_before))
    n = mem_ctx.factstore.count()
    run_backfill(mem_ctx, "c.tick_exposure", patients=["SYN-001", "SYN-002", "SYN-004"])
    assert mem_ctx.factstore.count() == n
    assert mem_ctx.outbox.count("backfill_done") == 2
    rep2 = run_backfill(mem_ctx, "c.tick_exposure", patients=["SYN-001", "SYN-004"], max_docs=1)
    assert rep2.incomplete and len(rep2.processed) == 1
    skipped = mem_ctx.rawstore.get(rep2.candidates[1]).patient_id
    assert Part2API(mem_ctx).get_gaps(skipped, ["c.tick_exposure"], include_known=True)[0].backfill_status == "incomplete"
