"""Phase 6: fact store writer and bitemporal views (SYN-001 via the deterministic fixture writer)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from accum.fixtures import load_patient
from accum.pipeline import ingest_nhanes_rows
from tests.nhanes_helpers import load_sample

pytestmark = pytest.mark.graph


def D(*a):
    return datetime(*a, tzinfo=timezone.utc)


def meds(views):
    return sorted((v.fact.value.get("dose") or "-") for v in views
                  if v.fact.concept_id == "c.medication" and v.fact.item_key == "metformin")


def test_v1_current_metformin_1000(ctx):
    load_patient(ctx, "SYN-001")
    doses = meds(ctx.views.current("SYN-001"))
    assert "1000 mg" in doses and "500 mg" not in doses


def test_v2_as_of_2024_09_metformin_500(ctx):
    load_patient(ctx, "SYN-001")
    doses = meds(ctx.views.as_of("SYN-001", D(2024, 9, 1)))
    assert "500 mg" in doses and "1000 mg" not in doses


def test_v3_timeline_both_versions_in_order(ctx):
    load_patient(ctx, "SYN-001")
    tl = [v for v in ctx.views.timeline("SYN-001", "metformin") if v.fact.value.get("dose")]
    assert [v.fact.value["dose"] for v in tl] == ["500 mg", "1000 mg"]
    assert tl[0].closed and tl[0].fact.valid_to == D(2025, 6, 10)
    assert not tl[1].closed and tl[1].fact.valid_from == D(2025, 6, 10)


def test_v4_late_lab_known_at(ctx):
    lp = load_patient(ctx, "SYN-001")
    late = lp.docs["d6"]
    before = late.received_at - timedelta(seconds=1)
    ldl_dates = lambda views: {v.fact.valid_from.date().isoformat() for v in views if v.fact.concept_id == "c.ldl_c"}  # noqa: E731
    assert "2023-08-14" not in ldl_dates(ctx.views.as_known_at("SYN-001", before))
    assert "2023-08-14" in ldl_dates(ctx.views.as_of("SYN-001", D(2023, 9, 1)))


def test_v5_diff_across_dose_change(ctx):
    lp = load_patient(ctx, "SYN-001", only=["d1", "d2", "d3", "d4"])
    t_before = ctx.outbox.poll()[-1].at
    load_patient(ctx, "SYN-001", only=["d5"])
    d5 = lp.docs["d1"]  # noqa: F841
    t_after = datetime.now(timezone.utc)
    diff = ctx.views.diff("SYN-001", D(2025, 6, 9), D(2025, 6, 11))
    closed_meds = [f for f in diff["closed"] if f.concept_id == "c.medication"]
    added_meds = [f for f in diff["added"] if f.concept_id == "c.medication"]
    assert len(added_meds) == 1 and added_meds[0].value["dose"] == "1000 mg"
    # one interval closed: the 500 mg statement (and its dose-less restatement) now end at 2025-06-10
    assert closed_meds and all(f.valid_to == D(2025, 6, 10) for f in closed_meds)
    assert {f.value.get("dose") for f in closed_meds} <= {"500 mg", None}
    assert sum(1 for f in closed_meds if f.value.get("dose") == "500 mg") == 1
    assert t_before <= t_after


def test_v6_nhanes_cycle_fact_time_uncertain(ctx):
    header, rows = load_sample(n=3)
    ingest_nhanes_rows(ctx, rows, header)
    pid = "NH1720-" + str(int(float(rows[0]["SEQN"])))
    views = ctx.views.as_of(pid, D(2018, 6, 1))
    labs = [v for v in views if v.fact.kind.value == "measurement"]
    assert labs and all(v.time_uncertain for v in labs)


def test_v7_group_isolation(ctx):
    load_patient(ctx, "SYN-001")
    load_patient(ctx, "SYN-002")
    for view in (ctx.views.current("SYN-001"), ctx.views.as_known_at("SYN-001", datetime.now(timezone.utc)),
                 ctx.views.timeline("SYN-001", "c.condition")):
        assert view and all(v.fact.patient_id == "SYN-001" for v in view)
