"""Phase 5: deterministic, lossless NHANES ingestion."""
from __future__ import annotations

import time
import uuid
from datetime import date

import pytest

from accum import config
from accum.ingest.structured.nhanes import NhanesMapper, _blank, load_mapping, read_csv
from accum.models import LabelRole, TimePrecision
from accum.pipeline import ingest_nhanes_rows
from tests.conftest import falkor_reachable
from tests.nhanes_helpers import compare_row, load_sample


@pytest.fixture(scope="module")
def nh(tmp_path_factory):
    """200 seeded adults ingested once for the module."""
    if not falkor_reachable():
        pytest.skip("FalkorDB not reachable")
    from accum.context import Context

    header, rows = load_sample()
    ctx = Context.create(workspace=tmp_path_factory.mktemp("nh"), namespace=f"n{uuid.uuid4().hex[:8]}")
    stats = ingest_nhanes_rows(ctx, rows, header)
    yield ctx, header, rows, stats
    ctx.factstore.drop_namespace()
    ctx.close()


def _latest(ctx, pid):
    latest = {}
    for f in ctx.factstore.versions(pid):
        if f.fact_id not in latest or f.version > latest[f.fact_id].version:
            latest[f.fact_id] = f
    return [f for f in latest.values() if f.superseded_at is None]


@pytest.mark.unit
def test_n1_every_column_mapped_or_ignored():
    path = config.resolve_path(config.get("nhanes.csv"))
    if not path.exists():
        pytest.skip("NHANES CSV missing")
    header, _ = read_csv(path)
    mapping = load_mapping()
    cols = {c["column"]: c for c in mapping["columns"]}
    assert set(header) == set(cols), (set(header) ^ set(cols))
    for col, spec in cols.items():
        assert (spec.get("concept_id") or spec.get("role") or spec.get("ignore")), col
        if "ignore" in spec:
            assert len(spec["ignore"]) > 10, f"{col}: ignore needs a reason"


@pytest.mark.graph
def test_n2_round_trip(nh):
    ctx, header, rows, _ = nh
    mapper = NhanesMapper()
    bad = {}
    for row in rows:
        pid = mapper.patient_id(row)
        problems = compare_row(mapper, row, mapper.rebuild_row(_latest(ctx, pid)))
        if problems:
            bad[pid] = problems
    assert not bad, list(bad.items())[:5]


@pytest.mark.graph
def test_n3_missing_never_zero_or_absent(nh):
    ctx, header, rows, _ = nh
    mapper = NhanesMapper()
    by_pid = {mapper.patient_id(r): r for r in rows}
    zero_from_missing = 0
    for pid, row in by_pid.items():
        for f in _latest(ctx, pid):
            col = f.attributes.get("source_column")
            if col and _blank(row.get(col)):
                zero_from_missing += int(f.value == 0 or f.assertion == "absent")
    assert zero_from_missing == 0


@pytest.mark.graph
def test_n4_dual_columns_one_fact(nh):
    ctx, header, rows, _ = nh
    mapper = NhanesMapper()
    duals = {spec["concept_id"] for spec in mapper.cols.values() if spec.get("dual_of")}
    for row in rows:
        facts = _latest(ctx, mapper.patient_id(row))
        for cid in duals:
            assert sum(1 for f in facts if f.concept_id == cid) <= 1, (row["SEQN"], cid)


@pytest.mark.graph
def test_n5_label_roles(nh):
    ctx, *_ = nh
    for f in ctx.factstore.all_versions():
        if f.label_role == LabelRole.REPORTED_ACTION:
            assert f.kind.value == "reported"
        assert f.label_role != LabelRole.CLINICIAN_ACTION


@pytest.mark.graph
def test_n6_survey_meta_only_in_eval_store(nh):
    ctx, header, rows, _ = nh
    assert not any(f.label_role == LabelRole.SURVEY_META for f in ctx.factstore.all_versions())
    mapper = NhanesMapper()
    assert ctx.evalstore.survey_meta_patients("nhanes_2017_2020") == {mapper.patient_id(r) for r in rows}


@pytest.mark.graph
def test_n7_idempotent(nh):
    ctx, header, rows, _ = nh
    facts_before, events_before = ctx.factstore.count(), ctx.outbox.count()
    stats = ingest_nhanes_rows(ctx, rows, header)
    assert stats["duplicates"] == len(rows)
    # even a forced re-extraction writes nothing new (deterministic ids)
    from accum.pipeline import ingest_document

    for doc in ctx.rawstore.list(doc_type="lab_panel_row")[:20]:
        ingest_document(ctx, doc, force=True)
    assert (ctx.factstore.count(), ctx.outbox.count()) == (facts_before, events_before)


@pytest.mark.graph
def test_n8_cycle_precision_and_not_synthetic(nh):
    ctx, *_ = nh
    for f in ctx.factstore.all_versions():
        assert f.valid_precision == TimePrecision.CYCLE
        assert ctx.rawstore.get(f.provenance.doc_id).synthetic is False


@pytest.mark.graph
@pytest.mark.slow
def test_n9_scale_baseline(tmp_path, falkor):
    from accum.context import Context

    header, rows = load_sample(n=1000, seed=7)
    ctx = Context.create(workspace=tmp_path / "ws", namespace=f"s{uuid.uuid4().hex[:8]}")
    t0 = time.perf_counter()
    stats = ingest_nhanes_rows(ctx, rows, header)
    secs = time.perf_counter() - t0
    n_facts = ctx.factstore.count()
    ctx.factstore.drop_namespace()
    progress = config.resolve_path("docs/progress.md")
    progress.parent.mkdir(parents=True, exist_ok=True)
    with progress.open("a") as fh:
        fh.write(f"\n- N9 baseline ({date.today().isoformat()}): ingested {stats['rows']} NHANES adults "
                 f"({n_facts} facts) in {secs:.1f} s ({stats['rows'] / secs:.1f} rows/s).\n")
    assert stats["rows"] == 1000
