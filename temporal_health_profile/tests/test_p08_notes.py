"""Phase 8: LLM extraction from clinical notes (design B, ADR-002).

E1-E9 run the real model path through the record/replay cache (marker llm). Without ANTHROPIC_API_KEY and
without cached responses they skip. The `unit` tests below check the deterministic post-processing only.
"""
from __future__ import annotations

import itertools
from datetime import datetime, timezone

import pytest

from accum import config
from accum.fixtures import load_spec, match, put_documents
from accum.ingest.unstructured.notes import NotesExtractor, extraction_schema, locate
from accum.models import LabelRole, TimePrecision
from accum.pipeline import ingest_document
from tests.llm_helpers import run_or_skip

PATIENTS = ["SYN-001", "SYN-002", "SYN-003", "SYN-004", "SYN-005"]


def extract_patient(ctx, patient: str, mode: str | None = None):
    """Ingest a fixture patient through the LLM extractor, documents in date order."""
    spec = load_spec(patient)
    lp = put_documents(ctx, spec)
    facts = []
    for key in sorted(lp.order, key=lambda k: lp.docs[k].authored_at):
        doc = lp.docs[key]
        out = run_or_skip(ctx.extras.setdefault("notes_extractor", NotesExtractor(ctx)).extract, doc, mode=mode)
        facts += out.facts
        from accum.pipeline import commit

        commit(ctx, doc, out.facts, out.corrections, at=doc.received_at, embed=True)
    return spec, lp, facts


def _doc_ids(lp):
    return {k: d.doc_id for k, d in lp.docs.items()}


# ------------------------------------------------------------------------------------------------ LLM tests


@pytest.mark.llm
@pytest.mark.graph
def test_e1_precision_recall(ctx):
    tp = fp = fn = 0
    report = {}
    for p in PATIENTS:
        spec, lp, facts = extract_patient(ctx, p)
        m = match(spec, facts, ctx.registry, _doc_ids(lp))
        report[p] = (m["precision"], m["recall"])
        tp, fp, fn = tp + m["tp"], fp + m["fp"], fn + m["fn"]
    precision, recall = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
    out = config.resolve_path("var/eval/e1.txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"precision={precision:.3f} recall={recall:.3f} per_patient={report}\n")
    assert recall >= 0.85 and precision >= 0.90, report


@pytest.mark.llm
@pytest.mark.graph
def test_e2_negation(ctx):
    _, _, facts = extract_patient(ctx, "SYN-002")
    lumps = [f for f in facts if f.concept_id == "c.breast_lump"]
    assert lumps and all(f.assertion == "absent" for f in lumps)
    _, _, facts1 = extract_patient(ctx, "SYN-001")
    assert any(f.concept_id == "c.rash" and f.assertion == "absent" for f in facts1)


@pytest.mark.llm
@pytest.mark.graph
def test_e3_family_history(ctx):
    _, _, facts = extract_patient(ctx, "SYN-002")
    bc = [f for f in facts if f.concept_id == "c.condition" and "breast" in (f.value or {}).get("name", "")]
    assert bc and all(f.subject == "family_member" for f in bc)
    assert any(f.relation and "mother" in f.relation.lower() for f in bc)
    assert not any(f.subject == "patient" and f.assertion == "present" and "cancer" in (f.value or {}).get("name", "")
                   for f in facts if f.concept_id == "c.condition")


@pytest.mark.llm
@pytest.mark.graph
def test_e4_time_expressions(ctx):
    _, _, facts = extract_patient(ctx, "SYN-004")
    ns = next(f for f in facts if f.concept_id == "c.night_sweats")
    assert ns.valid_from == datetime(2025, 3, 1, tzinfo=timezone.utc) and ns.valid_precision == TimePrecision.MONTH
    sh = next(f for f in facts if f.concept_id == "c.illness_episode")
    assert sh.valid_precision == TimePrecision.APPROXIMATE
    smoke = next(f for f in facts if f.concept_id == "c.tobacco_smoking" and (f.value or {}).get("status") == "current")
    assert smoke.valid_from.year == 1990 and smoke.valid_to == datetime(2020, 1, 1, tzinfo=timezone.utc)


@pytest.mark.llm
@pytest.mark.graph
def test_e5_rare_terms_do_not_collapse(ctx):
    spec, _, facts = extract_patient(ctx, "SYN-003")
    forbidden = set(spec["forbidden_concepts"])
    assert not [f for f in facts if f.concept_id in forbidden]
    names = {ctx.registry.get(f.concept_id).name.lower() for f in facts}
    assert any("beighton" in n for n in names)
    assert any("hyperextens" in n or "stretch" in n or "elastic" in n for n in names)


@pytest.mark.llm
@pytest.mark.graph
def test_e6_units_in_text(ctx):
    _, _, facts = extract_patient(ctx, "SYN-001")
    ldl = sorted((f for f in facts if f.concept_id == "c.ldl_c"), key=lambda f: f.valid_from)
    assert [round(f.value, 2) for f in ldl] == [pytest.approx(162 / 38.67, rel=0.01), pytest.approx(3.6, rel=0.01)]
    assert all(f.unit == "mmol/L" for f in ldl)


@pytest.mark.llm
@pytest.mark.graph
@pytest.mark.slow
def test_e7_stability(ctx):
    keysets = []
    for i in range(3):
        c2 = ctx.__class__.create(workspace=ctx.workspace.parent / f"e7_{i}", namespace=f"{ctx.namespace}e7{i}")
        try:
            facts = []
            for p in PATIENTS:
                facts += extract_patient(c2, p, mode="off")[2]
            keysets.append({(c2.registry.get(f.concept_id).name.lower(), f.assertion, f.subject) for f in facts})
        finally:
            c2.factstore.drop_namespace()
    for a, b in itertools.combinations(keysets, 2):
        assert len(a & b) / len(a | b) >= 0.9


@pytest.mark.llm
@pytest.mark.graph
def test_e8_referral_is_clinician_action_event(ctx):
    _, _, facts = extract_patient(ctx, "SYN-002")
    ref = [f for f in facts if f.concept_id == "c.referral"]
    assert ref and all(f.kind.value == "event" and f.label_role == LabelRole.CLINICIAN_ACTION for f in ref)


@pytest.mark.llm
@pytest.mark.graph
def test_e9_spans_contain_evidence(ctx):
    for p in PATIENTS:
        _, lp, facts = extract_patient(ctx, p)
        for f in facts:
            assert f.provenance.span is not None, (p, f.concept_id)
            text = ctx.rawstore.text(f.provenance.doc_id)
            quote = text[f.provenance.span[0]:f.provenance.span[1]]
            c = ctx.registry.get(f.concept_id)
            terms = [c.name, *c.aliases]
            if isinstance(f.value, dict) and f.value.get("name"):
                terms.append(f.value["name"])
            if f.original_value:
                terms.append(f.original_value)
            words = {w for t in terms for w in t.lower().replace("(", " ").replace(")", " ").split() if len(w) > 2}
            assert words & set(quote.lower().replace("(", " ").replace(")", " ").replace(":", " ").split()) or \
                any(t.lower() in quote.lower() for t in terms), (quote, terms)


# ------------------------------------------------------------------------------------------------ unit (no LLM)


@pytest.mark.unit
def test_schema_generated_from_live_registry(mem_ctx):
    schema = extraction_schema(mem_ctx.registry.live())
    ids = schema["properties"]["facts"]["items"]["properties"]["concept_id"]["enum"]
    assert "c.ldl_c" in ids and "c.tick_exposure" not in ids
    from accum.registry.store import FieldProposal

    mem_ctx.registry.add(FieldProposal(name="tick_exposure", kind="event", description="Tick bite or tick habitat."),
                         created_by="t")
    ids = extraction_schema(mem_ctx.registry.live())["properties"]["facts"]["items"]["properties"]["concept_id"]["enum"]
    assert "c.tick_exposure" in ids


@pytest.mark.unit
def test_postprocessing_negation_family_units_time(mem_ctx):
    """Deterministic post-processing of a fixed structured output (not a model-quality test)."""
    spec = load_spec("SYN-004")
    lp = put_documents(mem_ctx, spec)
    doc = lp.docs["d1"]
    text = mem_ctx.rawstore.text(doc.doc_id)
    data = {"facts": [
        {"concept_id": "c.night_sweats", "assertion": "present", "subject": "patient", "relation": None,
         "value_number": None, "unit": None, "value_fields": [], "evidence": "Night sweats since March",
         "time_expression": "since March", "end_time_expression": None, "is_correction": False},
        {"concept_id": "c.glucose", "assertion": "present", "subject": "patient", "relation": None,
         "value_number": 6.1, "unit": "mmol/L", "value_fields": [], "evidence": "fasting glucose 6.1 mmol/L",
         "time_expression": None, "end_time_expression": None, "is_correction": False},
        {"concept_id": "c.tobacco_smoking", "assertion": "present", "subject": "patient", "relation": None,
         "value_number": None, "unit": None, "value_fields": [{"key": "status", "value": "current"}],
         "evidence": "Smoked cigarettes from age 20 until 2019", "time_expression": "from age 20",
         "end_time_expression": "until 2019", "is_correction": False},
        {"concept_id": "c.date_of_birth", "assertion": "present", "subject": "patient", "relation": None,
         "value_number": None, "unit": None, "value_fields": [{"key": "value", "value": "1970-05-20"}],
         "evidence": "1970-05-20", "time_expression": None, "end_time_expression": None, "is_correction": False},
    ], "unmapped": []}
    out = NotesExtractor(mem_ctx).from_llm(doc, text, data, at=doc.received_at)
    by = {f.concept_id: f for f in out.facts}
    assert by["c.night_sweats"].valid_from == datetime(2025, 3, 1, tzinfo=timezone.utc)
    assert by["c.glucose"].value == pytest.approx(6.1) and by["c.glucose"].unit == "mmol/L"
    s = by["c.tobacco_smoking"]
    assert s.valid_from.year == 1990 and s.valid_to == datetime(2020, 1, 1, tzinfo=timezone.utc)
    for f in out.facts:
        assert f.provenance.span and text[slice(*f.provenance.span)] in text


@pytest.mark.unit
def test_locate_spans():
    t = "Labs today: fasting glucose 6.1 mmol/L,\ncreatinine 88 µmol/L."
    assert locate(t, "creatinine 88 µmol/L") is not None
    assert locate(t, "fasting  glucose 6.1") is not None
    assert locate(t, "not there") is None
