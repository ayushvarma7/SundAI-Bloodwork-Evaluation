"""Phase 7: deterministic temporal reconciliation."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from accum.fixtures import load_patient

pytestmark = pytest.mark.graph


def D(*a):
    return datetime(*a, tzinfo=timezone.utc)


def test_k1_dose_change_closes_and_opens(ctx):
    load_patient(ctx, "SYN-001")
    tl = {v.fact.value.get("dose"): v.fact for v in ctx.views.timeline("SYN-001", "metformin")}
    assert tl["500 mg"].valid_to == D(2025, 6, 10)
    assert tl["1000 mg"].valid_from == D(2025, 6, 10) and tl["1000 mg"].valid_to is None


def test_k2_entered_in_error(ctx):
    load_patient(ctx, "SYN-001")
    pen = lambda views: [v for v in views if v.fact.concept_id == "c.allergy" and v.fact.item_key == "penicillin"]  # noqa: E731
    assert not pen(ctx.views.current("SYN-001"))
    assert pen(ctx.views.as_known_at("SYN-001", D(2024, 12, 31)))
    tl = pen(ctx.views.timeline("SYN-001", "c.allergy"))
    assert tl and tl[0].retracted


def test_k3_measurements_never_invalidated(ctx):
    load_patient(ctx, "SYN-001")
    ldl = [f for f in ctx.factstore.versions("SYN-001") if f.concept_id == "c.ldl_c"]
    assert {f.valid_from.date().isoformat() for f in ldl} == {"2023-08-14", "2025-02-01"}
    assert all(f.superseded_at is None for f in ldl)
    assert all(f.version == 1 for f in ldl)
    for e in ctx.factstore.raw_invalidations("SYN-001"):
        if e["kind"] == "measurement":
            assert e["expired_at"] is None


def _sig(views):
    out = []
    for v in views:
        f = v.fact
        out.append((f.concept_id, f.subject, f.relation, f.assertion, repr(f.value), f.unit,
                    f.valid_from, f.valid_to, f.valid_precision.value, v.retracted, v.closed))
    return sorted(out, key=repr)


def test_k4_order_invariance(ctx):
    load_patient(ctx, "SYN-001", order="forward", patient_id="SYN-001-fwd")
    load_patient(ctx, "SYN-001", order="reverse", patient_id="SYN-001-rev")
    assert _sig(ctx.views.current("SYN-001-fwd")) == _sig(ctx.views.current("SYN-001-rev"))
    concepts = {f.concept_id for f in ctx.factstore.versions("SYN-001-fwd")}
    for c in concepts:
        assert _sig(ctx.views.timeline("SYN-001-fwd", c)) == _sig(ctx.views.timeline("SYN-001-rev", c)), c


def test_k5_graph_conflicts_logged_rules_win(ctx):
    load_patient(ctx, "SYN-001")
    ldl = next(f for f in ctx.factstore.versions("SYN-001") if f.concept_id == "c.ldl_c")
    # Simulate Graphiti's LLM invalidating an old LDL because a new one arrived.
    ctx.factstore.tamper_for_test("SYN-001", ldl.fact_id, ldl.version, "2025-02-01T00:00:00+00:00")
    conflicts = ctx.reconciler.check_graph_conflicts("SYN-001")
    assert any(c["fact_id"] == ldl.fact_id for c in conflicts)
    assert any(r["fact_id"] == ldl.fact_id for r in ctx.reconciler.conflicts())
    assert not ctx.reconciler.check_graph_conflicts("SYN-001")  # repaired
    test_k1_assertions(ctx)
    test_k3_assertions(ctx)


def test_k1_assertions(ctx):
    tl = {v.fact.value.get("dose"): v.fact for v in ctx.views.timeline("SYN-001", "metformin")}
    assert tl["500 mg"].valid_to == D(2025, 6, 10) and tl["1000 mg"].valid_to is None


test_k1_assertions.__test__ = False  # helper, not a test


def test_k3_assertions(ctx):
    for e in ctx.factstore.raw_invalidations("SYN-001"):
        if e["kind"] == "measurement":
            assert e["invalid_at"] is None and e["expired_at"] is None


test_k3_assertions.__test__ = False
