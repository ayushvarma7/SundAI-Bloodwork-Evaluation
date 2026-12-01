"""Phase 9: dynamic schema proposals and governance."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from accum.fixtures import load_patient, load_spec, put_documents
from accum.ingest.unstructured.notes import NotesExtractor
from accum.part2_api import Part2API
from accum.registry.store import FieldProposal
from tests.llm_helpers import run_or_skip
from tests.test_p08_notes import extract_patient

TICK = FieldProposal(name="tick_exposure", aliases=["tick bite", "tick contact"], kind="event",
                     value_type={"status": ["present", "absent", "unknown"], "date": "optional", "location": "optional"},
                     description="Documented or patient-reported tick bite, or time spent in tick habitat.")


def _unmapped(name, desc, kind="state", value_kind="status", evidence=None, value=None, unit=None, scale=None, hpo=None):
    return {"name": name, "description": desc, "kind": kind, "value_kind": value_kind, "assertion": "present",
            "subject": "patient", "relation": None, "value_number": value, "value_text": None, "unit": unit,
            "scale_max": scale, "hpo_id": hpo, "evidence": evidence or name, "time_expression": None,
            "end_time_expression": None}


# ------------------------------------------------------------------------------------------------ LLM tests


@pytest.mark.llm
@pytest.mark.graph
def test_d1_oura_readiness_provisional(ctx):
    _, _, facts = extract_patient(ctx, "SYN-005")
    ready = [f for f in facts if "readiness" in ctx.registry.get(f.concept_id).name.lower()]
    assert ready and all("provisional_concept" in f.flags for f in ready)
    c = ctx.registry.get(ready[0].concept_id)
    assert c.status == "provisional" and c.kind.value == "measurement" and c.description


@pytest.mark.llm
@pytest.mark.graph
def test_d2_readiness_synonyms_one_concept(ctx):
    _, _, facts = extract_patient(ctx, "SYN-005")
    ready = {f.concept_id for f in facts if "readiness" in ctx.registry.get(f.concept_id).name.lower()
             or any("readiness" in a.lower() for a in ctx.registry.get(f.concept_id).aliases)}
    hrv = {f.concept_id for f in facts if "hrv" in ctx.registry.get(f.concept_id).name.lower()
           or "heart rate variability" in ctx.registry.get(f.concept_id).name.lower()}
    assert len(ready) == 1 and len(hrv) == 1


@pytest.mark.llm
@pytest.mark.graph
def test_d3_requested_field_extracted_without_code_change(ctx):
    api = Part2API(ctx)
    res = api.request_fields([TICK], requested_by="part2:plan#212", reason="Lyme vs reactive arthritis")
    assert res[0].status == "active"
    _, _, facts = extract_patient(ctx, "SYN-001")
    assert any(f.concept_id == "c.tick_exposure" and f.assertion == "present" for f in facts)


@pytest.mark.llm
@pytest.mark.graph
def test_d4_beighton_provisional_measurement(ctx):
    _, _, facts = extract_patient(ctx, "SYN-003")
    b = [f for f in facts if "beighton" in ctx.registry.get(f.concept_id).name.lower()]
    assert b and all(f.value == 7 for f in b)
    c = ctx.registry.get(b[0].concept_id)
    assert c.kind.value == "measurement" and c.concept_id not in ("c.joint_pain",)
    assert c.scale and c.scale.get("max") == 9


# ------------------------------------------------------------------------------------------------ mechanics (no LLM)


def _doc(mem_ctx, patient="SYN-003", key="d1"):
    lp = put_documents(mem_ctx, load_spec(patient))
    doc = lp.docs[key]
    return doc, mem_ctx.rawstore.text(doc.doc_id)


@pytest.mark.unit
def test_d1_mechanics_unmapped_becomes_provisional(mem_ctx):
    doc, text = _doc(mem_ctx, "SYN-005", "d1")
    data = {"facts": [], "unmapped": [_unmapped("Oura readiness score", "Daily readiness score (0-100) from an Oura ring.",
                                                kind="measurement", value_kind="number", value=62,
                                                evidence="Oura readiness score: 62")]}
    out = NotesExtractor(mem_ctx).from_llm(doc, text, data, at=doc.received_at)
    assert len(out.facts) == 1 and "provisional_concept" in out.facts[0].flags
    c = mem_ctx.registry.get(out.facts[0].concept_id)
    assert c.status == "provisional" and c.created_by.startswith("extractor:")
    assert out.facts[0].value == 62 and out.facts[0].unit == "{score}"


@pytest.mark.unit
def test_d4_mechanics_beighton_scale(mem_ctx):
    doc, text = _doc(mem_ctx)
    data = {"facts": [], "unmapped": [_unmapped("Beighton score", "Beighton hypermobility score (0-9).", kind="measurement",
                                                value_kind="number", value=7, scale=9, evidence="Beighton score 7/9")]}
    out = NotesExtractor(mem_ctx).from_llm(doc, text, data, at=doc.received_at)
    c = mem_ctx.registry.get(out.facts[0].concept_id)
    assert c.concept_id != "c.joint_pain" and c.kind.value == "measurement" and c.scale == {"min": 0, "max": 9}


@pytest.mark.unit
def test_d2_synonym_proposals_no_sprawl(mem_ctx):
    data = yaml.safe_load((Path(__file__).parent / "fixtures" / "synonym_proposals.yaml").read_text())
    created, aliased, review = set(), 0, 0
    for p in data["proposals"]:
        res = mem_ctx.registry.add(FieldProposal(**p["proposal"]), created_by="extractor:notes_llm@1",
                                   initial_status="provisional")
        if res.status in ("provisional", "active"):
            created.add(res.concept_id)
        elif res.status == "rejected" and res.pointer:
            aliased += 1
        elif res.status == "review":
            review += 1
    assert len(created) <= len(data["real_concepts"]), created
    assert len(created) + aliased + review == len(data["proposals"])


@pytest.mark.unit
def test_d5_schema_version_after_activation(mem_ctx):
    load_patient(mem_ctx, "SYN-002")
    before = {f.schema_version for f in mem_ctx.factstore.versions("SYN-002")}
    v_before = mem_ctx.registry.version
    Part2API(mem_ctx).request_fields([TICK], requested_by="part2", reason="test")
    assert mem_ctx.registry.version > v_before
    load_patient(mem_ctx, "SYN-004")
    after = {f.schema_version for f in mem_ctx.factstore.versions("SYN-004")}
    assert max(before) < min(after) == mem_ctx.registry.version
    assert {f.schema_version for f in mem_ctx.factstore.versions("SYN-002")} == before


@pytest.mark.unit
def test_d6_near_duplicate_from_extractor_goes_to_review(mem_ctx):
    doc, text = _doc(mem_ctx)
    data = {"facts": [], "unmapped": [_unmapped("vitamin D level", "Serum vitamin D level measured in blood.",
                                                kind="measurement", value_kind="number", value=20, evidence="soft")]}
    out = NotesExtractor(mem_ctx).from_llm(doc, text, data, at=doc.received_at)
    assert out.proposals[0]["status"] == "review" and not out.facts
    assert mem_ctx.registry.find("vitamin D level") is None


@pytest.mark.unit
def test_d7_proposal_cap(mem_ctx):
    doc, text = _doc(mem_ctx)
    novel = [("Beighton score", "Beighton joint hypermobility score from 0 to 9."),
             ("hyperextensible skin", "Skin that stretches beyond normal limits."),
             ("bruising susceptibility", "Bruises easily after minor trauma."),
             ("recurrent shoulder dislocation", "Repeated dislocation of the glenohumeral joint."),
             ("atrophic scars", "Wide, thin, papyraceous scars after skin injury."),
             ("piezogenic papules", "Fat herniations on the heels when standing."),
             ("blue sclerae", "Bluish tint of the whites of the eyes."),
             ("velvety skin texture", "Unusually soft, velvety feel of the skin.")]
    data = {"facts": [], "unmapped": [_unmapped(n, d, evidence="soft") for n, d in novel]}
    out = NotesExtractor(mem_ctx).from_llm(doc, text, data, at=doc.received_at)
    statuses = [p["status"] for p in out.proposals]
    assert statuses.count("provisional") == 5 and statuses.count("review") == 3, statuses
