"""Phase 3: versioned, governed schema registry."""
from __future__ import annotations

import pytest

from accum.embeddings import get_embedder
from accum.registry.ops import Registry
from accum.registry.pydantic_gen import model_for
from accum.registry.shapes import normalized_shape
from accum.registry.store import FieldProposal

pytestmark = pytest.mark.unit

GOLDEN_LOINC = {
    "c.hba1c": "4548-4", "c.total_cholesterol": "2093-3", "c.hdl_c": "2085-9", "c.ldl_c": "13457-7",
    "c.triglycerides": "2571-8", "c.glucose": "2345-7", "c.creatinine": "2160-0", "c.alt": "1742-6",
    "c.hemoglobin": "718-7", "c.platelets": "777-3", "c.wbc": "6690-2", "c.hs_crp": "30522-7",
}

TICK = FieldProposal(
    name="tick_exposure", aliases=["tick bite", "tick contact"], kind="event",
    value_type={"status": ["present", "absent", "unknown"], "date": "optional", "location": "optional"},
    description="Documented or patient-reported tick bite, or time spent in tick habitat.",
)


@pytest.fixture()
def reg(tmp_path):
    return Registry(tmp_path / "registry.sqlite", get_embedder())


def test_g1_seed_loads_with_loinc_and_units(reg):
    labs = [c for c in reg.active() if c.kind.value == "measurement"]
    assert labs
    for c in labs:
        assert c.ontology.get("loinc"), c.concept_id
        assert c.canonical_unit, c.concept_id
    for cid, code in GOLDEN_LOINC.items():
        assert reg.get(cid).ontology["loinc"] == code
    for cid in ("c.medication", "c.condition", "c.allergy", "c.residence", "c.travel", "c.occupation", "c.sex", "c.age"):
        assert reg.get(cid) is not None


def test_g2_add_tick_exposure_auto_active(reg):
    res = reg.add(TICK, created_by="part2:plan#212", reason="Distinguish Lyme arthritis from reactive arthritis")
    assert res.status == "active" and res.version == 1
    c = reg.get(res.concept_id)
    assert c.created_by == "part2:plan#212" and c.reason.startswith("Distinguish")


def test_g3_alias_duplicate_rejected_with_pointer(reg):
    res = reg.add(FieldProposal(name="Vit D", kind="measurement", description="vitamin D blood level",
                                value_type={"value": "number", "unit": "string"}), created_by="t")
    assert res.status == "rejected" and res.pointer == "c.vitamin_d_25oh"


def test_g4_near_duplicate_goes_to_review(reg):
    res = reg.add(FieldProposal(name="vitamin D level", kind="measurement",
                                description="Serum vitamin D level measured in blood.",
                                value_type={"value": "number", "unit": "string"}), created_by="t")
    assert res.status == "review" and res.pointer == "c.vitamin_d_25oh"
    assert reg.find("vitamin D level") is None
    assert any(r["review_id"] == res.review_id for r in reg.reviews())


def test_g5_extend_bumps_version_old_shape_kept(reg):
    reg.add(TICK, created_by="t")
    res = reg.extend("c.tick_exposure", created_by="t", reason="need body site", value_type={"body_site": "optional"})
    assert res.version == 2
    assert "body_site" not in reg.get("c.tick_exposure", version=1).value_type
    assert "body_site" in reg.get("c.tick_exposure").value_type


def test_g6_merge_creates_same_as(reg):
    reg.add(FieldProposal(name="lyme serology", kind="measurement", description="Borrelia antibody test",
                          value_type={"value": "string"}), created_by="t")
    reg.add(FieldProposal(name="borrelia antibody panel", kind="measurement",
                          description="Two-tier antibody test for Borrelia burgdorferi infection",
                          value_type={"value": "string"}), created_by="t", approved_by="reviewer")
    pending = reg.merge("c.borrelia_antibody_panel", "c.lyme_serology", created_by="t", reason="same test")
    assert pending.status == "review"
    reg.approve(pending.review_id, "reviewer")
    old = reg.get("c.borrelia_antibody_panel")
    assert old.same_as == ["c.lyme_serology"] and old.status == "deprecated"
    assert reg.resolve("c.borrelia_antibody_panel").concept_id == "c.lyme_serology"
    # facts keep their concept_id: the old id still resolves to a readable concept version
    assert reg.get("c.borrelia_antibody_panel", version=1).status == "active"


def test_g7_deprecate_removes_from_live_schema(reg):
    reg.add(TICK, created_by="t")
    reg.deprecate("c.tick_exposure", created_by="t", reason="test")
    assert "c.tick_exposure" not in {c.concept_id for c in reg.live()}
    assert reg.get("c.tick_exposure", version=1) is not None


def test_g8_pydantic_gen_matches_declared_shape(reg):
    reg.add(TICK, created_by="t")
    for c in reg.active():
        generated = normalized_shape(model_for(c).model_json_schema())
        declared = normalized_shape(c.json_schema())
        assert generated == declared, c.concept_id


def test_g9_race_adjusted_field_rejected(reg):
    res = reg.add(FieldProposal(name="race-adjusted eGFR", kind="measurement",
                                description="eGFR using the race coefficient", value_type={"value": "number"}),
                  created_by="part2")
    assert res.status == "rejected" and "blocklisted" in res.reason
