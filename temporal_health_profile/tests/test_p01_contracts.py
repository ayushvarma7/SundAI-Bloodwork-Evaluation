"""Phase 1: data contracts, deterministic ids, LLM cache."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from accum import config
from accum.factory import build_fact
from accum.ids import fact_id_for
from accum.llm_cache import CachedLLM, LLMCache
from accum.models import Fact, FactKind, Provenance, RawDocument

pytestmark = pytest.mark.unit

T0 = datetime(2024, 3, 4, tzinfo=timezone.utc)
T1 = datetime(2025, 6, 10, tzinfo=timezone.utc)


def base(**over):
    kw = dict(patient_id="SYN-001", concept_id="c.ldl_c", kind="measurement", assertion="present", value=4.19,
              unit="mmol/L", valid_precision="day", recorded_at=T1, doc_id="doc_a", extractor="x@1", run_id="r1",
              label_role="input", schema_version=1, valid_from=T0)
    kw.update(over)
    return build_fact(**kw)


def test_c1_valid_to_before_valid_from_rejected():
    with pytest.raises(ValidationError, match="valid_to < valid_from"):
        base(valid_from=T1, valid_to=T0)


def test_c2_numeric_measurement_needs_unit():
    with pytest.raises(ValidationError, match="unit"):
        base(unit=None)
    f = base(unit=None, flags=["unit_unnormalized"])
    assert "unit_unnormalized" in f.flags


def test_c3_inferred_kinds_need_reasoner_and_cites():
    for kind in ("hypothesis", "plan", "question"):
        with pytest.raises(ValidationError, match="reasoner"):
            base(kind=kind, value={"text": "x"}, unit=None, extractor="notes_llm@1", cites=["f_1"])
        with pytest.raises(ValidationError, match="cites"):
            base(kind=kind, value={"text": "x"}, unit=None, extractor="reasoner", cites=[])
        ok = base(kind=kind, value={"text": "x"}, unit=None, extractor="reasoner", cites=["f_1"])
        assert ok.is_inferred


def test_c4_imputed_blocked_unless_configured():
    with pytest.raises(ValidationError, match="imputed"):
        base(kind="imputed")
    with config.override(allow_imputed=True):
        assert base(kind="imputed").kind == FactKind.IMPUTED


def test_c5_deterministic_fact_id():
    a = fact_id_for("SYN-001", "c.ldl_c", "patient", 4.19, T0, "doc_a", (3, 9))
    b = fact_id_for("SYN-001", "c.ldl_c", "patient", 4.19, T0, "doc_a", (3, 9))
    c = fact_id_for("SYN-001", "c.ldl_c", "patient", 4.19, T0, "doc_b", (3, 9))
    assert a == b != c
    assert base().fact_id == base().fact_id
    assert base().fact_id != base(doc_id="doc_b").fact_id


def test_c6_json_round_trip_lossless():
    f = base(span=(10, 20), attributes={"nested": {"a": [1, 2]}}, reference_range="<3.0 mmol/L",
             flags=["provisional_concept"], subject="family_member", relation="mother")
    assert Fact.model_validate_json(f.model_dump_json()) == f
    p = Provenance(doc_id="d", span=(1, 2), extractor="e", run_id="r", confidence=0.5, cites=["x"])
    assert Provenance.model_validate_json(p.model_dump_json()) == p
    d = RawDocument(doc_id="d", patient_id="p", doc_type="clinic_note", authored_at=T0, authored_precision="day",
                    received_at=T1, source="synthetic", synthetic=True, licence="synthetic", content_path="raw/x")
    assert RawDocument.model_validate_json(d.model_dump_json()) == d
    from accum.registry.store import Concept

    c = Concept(concept_id="c.x", name="x", kind="event", value_type={"status": ["present", "absent"]},
                description="d", ontology={"hpo": "HP:1"})
    assert Concept.model_validate_json(c.model_dump_json()) == c


def test_c7_llm_cache_replays_without_network(tmp_path):
    cache = LLMCache(tmp_path)
    client = MagicMock()
    llm = CachedLLM(cache=cache, client_factory=lambda: client, model="m", effort="low", mode="record")
    req = dict(system="s", user="u", schema={"type": "object"})
    key = cache.key_for(llm.request_for(**req))
    cache.put(key, llm.request_for(**req), {"facts": [1]})
    assert llm.complete_json(**req) == {"facts": [1]}
    assert client.messages.create.call_count == 0
    assert client.beta.messages.create.call_count == 0
    assert llm.network_calls == 0
