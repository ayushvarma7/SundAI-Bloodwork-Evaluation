"""Part 1 changes required by Part 2 (designdoc2 section 6): R1, R2, R3, R4, R5."""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest

from accum.factory import build_fact
from accum.llm_cache import CachedLLM, LLMCache
from accum.models import FactKind, now_utc
from accum.part2_api import Part2API
from accum.pipeline import commit, put_and_ingest
from accum.registry.store import FieldProposal

pytestmark = pytest.mark.unit


def test_r1_clinician_assessment_is_evidence_hypothesis_is_not(mem_ctx):
    from accum.fixtures import load_patient

    load_patient(mem_ctx, "SYN-007", patient_id="P-R1")
    doc, _ = mem_ctx.rawstore.put('{"decision": "accept"}', patient_id="P-R1", doc_type="clinician_review",
                                  authored_at=now_utc(), authored_precision="exact", source="clinician_review",
                                  synthetic=True, licence="synthetic", received_at=now_utc())
    f = build_fact(patient_id="P-R1", concept_id="c.clinician_assessment", kind=FactKind.CLINICIAN_ASSESSMENT,
                   assertion="present", value={"decision": "accept", "target": "alt"}, valid_from=now_utc(),
                   valid_precision="exact", recorded_at=now_utc(), doc_id=doc.doc_id, extractor="clinician_review_mapper@1",
                   run_id="r", label_role="input", schema_version=mem_ctx.registry.version)
    commit(mem_ctx, doc, [f])
    api = Part2API(mem_ctx)
    ev = [v.fact.fact_id for v in mem_ctx.views.evidence_view("current", "P-R1")]
    assert f.fact_id in ev
    cite = next(v.fact.fact_id for v in mem_ctx.views.current("P-R1") if v.fact.concept_id == "c.alt")
    hid = api.write_inferred("P-R1", "hypothesis", {"text": "exercise-related ALT"}, [cite], "r1")
    assert hid not in [v.fact.fact_id for v in mem_ctx.views.evidence_view("current", "P-R1")]


def test_r2_seed_concepts_present_and_dedupe_passes(mem_ctx):
    reg = mem_ctx.registry
    for cid in ["c.goal", "c.exercise", "c.diet_pattern", "c.sleep", "c.symptom", "c.residence", "c.travel",
                "c.ast", "c.ck", "c.ferritin", "c.clinician_assessment"]:
        assert reg.get(cid) is not None and reg.get(cid).is_live, cid
    assert reg.get("c.egfr") is None and reg.get("c.bmi") is None  # derived values stay out of Part 1 (P8)
    res = reg.add(FieldProposal(name="family joint hypermobility", kind="reported",
                                description="First-degree relatives with joint hypermobility or dislocations."),
                  created_by="test", reason="R2")
    assert res.status == "active"


def test_r4_outbox_events_carry_kind_source_doc_type(mem_ctx):
    from accum.fixtures import load_patient

    load_patient(mem_ctx, "SYN-007", patient_id="P-R4")
    evs = [e for e in mem_ctx.outbox.poll(0) if e.type == "new_fact" and e.patient_id == "P-R4"]
    assert evs
    for e in evs:
        assert {"kind", "source", "doc_type"} <= set(e.payload)
    assert {e.payload["doc_type"] for e in evs} == {"clinic_note", "device_export", "lab_report"}


def test_r5_cache_key_includes_model_prompt_and_registry_version(tmp_path):
    cache = LLMCache(tmp_path)
    req = dict(system="s", user="u", schema={"type": "object"})
    a = CachedLLM(cache=cache, model="m1", mode="replay")
    b = CachedLLM(cache=cache, model="m2", mode="replay")
    assert cache.key_for(a.request_for(**req)) != cache.key_for(b.request_for(**req))
    k1 = cache.key_for(a.request_for(**req, prompt_version="p@1", registry_version=3))
    assert k1 != cache.key_for(a.request_for(**req, prompt_version="p@2", registry_version=3))
    assert k1 != cache.key_for(a.request_for(**req, prompt_version="p@1", registry_version=4))


class FastingGlucoseStub:
    """Part 1 LLM double for the narrow (single-concept) backfill extraction: reports 'fasting glucose' lines."""

    network_calls = 0

    def complete_json(self, *, system, user, schema, mode=None, **_):
        doc = user.split("<<<", 1)[1].rsplit(">>>", 1)[0]
        out = []
        for m in re.finditer(r"fasting glucose (\d+(?:\.\d+)?) (mmol/L|mg/dL)", doc, flags=re.I):
            out.append({"assertion": "present", "subject": "patient", "relation": None, "value_number": float(m.group(1)),
                        "unit": m.group(2), "value_fields": [], "evidence": m.group(0), "time_expression": None,
                        "end_time_expression": None})
        return {"mentions": out}


def test_r3_request_fields_waits_for_backfill_and_returns_new_facts(mem_ctx):
    mem_ctx.llm = FastingGlucoseStub()
    mem_ctx.extras.pop("notes_extractor", None)
    text = "CLINIC NOTE\nDate: 2025-05-02\nPatient: P-R3\nFasting glucose 6.4 mmol/L this morning.\n"
    doc, _ = mem_ctx.rawstore.put(text, patient_id="P-R3", doc_type="clinic_note",
                                  authored_at=datetime(2025, 5, 2, tzinfo=timezone.utc), authored_precision="day",
                                  source="synthetic", synthetic=True, licence="synthetic",
                                  received_at=datetime(2025, 5, 2, 17, tzinfo=timezone.utc))
    api = Part2API(mem_ctx)
    res = api.request_fields([FieldProposal(name="glucose", kind="measurement", value_type={"value": "number"},
                                            canonical_unit="mmol/L", description="glucose")],
                             requested_by="run:test", reason="R3", wait_seconds=30, patients=["P-R3"])
    assert res[0].status == "rejected" and res[0].pointer == "c.glucose"
    assert res[0].backfill_status == "done"
    assert len(res[0].new_fact_ids) == 1
    got = [v.fact for v in mem_ctx.views.current("P-R3") if v.fact.fact_id in res[0].new_fact_ids]
    assert got and abs(got[0].value - 6.4) < 1e-6
