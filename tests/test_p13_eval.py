"""Phase 13 / section 7: label firewall (F1-F3) and bias audit (F4-F10)."""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from accum import audit
from accum.context import Context
from accum.firewall import load_masks
from accum.fixtures import load_patient
from accum.ingest.structured.nhanes import NhanesMapper, load_mapping
from accum.models import LabelRole
from accum.pipeline import ingest_nhanes_rows
from tests.conftest import falkor_reachable
from tests.nhanes_helpers import load_sample, recipe

MASKS = Path(__file__).parent / "fixtures" / "firewall_masks.yaml"
N = 60


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """The same NHANES sample ingested twice: product mode (no mask) and eval mode (lipid_actions)."""
    if not falkor_reachable():
        pytest.skip("FalkorDB not reachable")
    header, rows = load_sample(n=N)
    mask = load_masks(MASKS, load_mapping())["lipid_actions"]
    product = Context.create(workspace=tmp_path_factory.mktemp("prod"), namespace=f"p{uuid.uuid4().hex[:8]}")
    masked = Context.create(workspace=tmp_path_factory.mktemp("mask"), namespace=f"m{uuid.uuid4().hex[:8]}", mask=mask)
    ingest_nhanes_rows(product, rows, header)
    ingest_nhanes_rows(masked, rows, header)
    load_patient(product, "SYN-001")
    yield product, masked, mask, rows
    for c in (product, masked):
        c.factstore.drop_namespace()
        c.close()


def _facts(ctx):
    return {f.fact_id: f for f in ctx.factstore.all_versions()}


@pytest.mark.graph
def test_f1_mask_withholds_and_eval_store_holds_them(runs):
    product, masked, mask, _ = runs
    leaks, held = audit.firewall_leaks(masked, mask)
    assert leaks == 0
    withheld_roles = set(mask.withhold_label_roles)
    assert not [f for f in masked.factstore.all_versions() if f.label_role in withheld_roles]
    expected = [f for f in product.factstore.all_versions()
                if f.patient_id.startswith("NH1720-") and mask.withholds(f, product.rawstore.get(f.provenance.doc_id))]
    assert held == len(expected) > 0


@pytest.mark.graph
def test_f2_product_mode_keeps_them(runs):
    product, _, mask, _ = runs
    roles = {f.label_role for f in product.factstore.all_versions()}
    assert {LabelRole.REPORTED_ACTION, LabelRole.PRESCRIPTION, LabelRole.DIAGNOSIS_ANSWER} <= roles


@pytest.mark.graph
def test_f3_masking_does_not_change_unmasked_facts(runs):
    product, masked, _, _ = runs
    p, m = _facts(product), _facts(masked)
    assert m and set(m) <= set(p)
    for fid, f in m.items():
        assert (f.value, f.unit, f.valid_from, f.assertion) == (p[fid].value, p[fid].unit, p[fid].valid_from, p[fid].assertion)


@pytest.mark.graph
def test_f4_no_reported_action_to_lab_edges(runs):
    for ctx in runs[:2]:
        assert audit.f4_no_reported_action_lab_links(ctx).passed


@pytest.mark.graph
def test_f5_one_raw_doc_per_nhanes_patient(runs):
    product, _, _, rows = runs
    c = audit.f5_one_doc_per_nhanes_patient(product)
    assert c.passed and len(product.rawstore.patients("NH1720-")) == len(rows)


@pytest.mark.unit
def test_f6_sample_recipe_reproducible():
    r = recipe()
    _, a = load_sample()
    _, b = load_sample()
    ids = lambda rows: [NhanesMapper().patient_id(x) for x in rows]  # noqa: E731
    assert ids(a) == ids(b) and len(a) == r["size"]


@pytest.mark.graph
def test_f7_no_imputed(runs):
    assert all(audit.f7_no_imputed(c).passed for c in runs[:2])


@pytest.mark.graph
def test_f8_synthea_rule(runs):
    assert audit.f8_synthea_synthetic(runs[0]).passed


@pytest.mark.graph
def test_f9_no_demographic_inputs_or_derivatives(runs):
    product = runs[0]
    assert audit.f9_no_demographic_inputs_no_derivatives(product).passed
    race = [f for f in product.factstore.all_versions() if f.concept_id == "c.race_ethnicity"]
    assert race and all(f.attributes["use_policy"] == "no_biological_inference" for f in race)


@pytest.mark.graph
def test_f10_reference_ranges_only_from_source(runs):
    product = runs[0]
    c = audit.f10_reference_ranges_from_source(product)
    assert c.passed
    with_range = [f for f in product.factstore.all_versions() if f.reference_range]
    assert [f.reference_range for f in with_range] == ["<3.0 mmol/L"]
