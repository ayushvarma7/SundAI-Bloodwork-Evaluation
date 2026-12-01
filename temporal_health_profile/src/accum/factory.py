"""One place that builds Fact objects (deterministic id, validation)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from accum.ids import fact_id_for
from accum.models import INTERVAL_KINDS, Fact, FactKind, LabelRole, Provenance, TimePrecision


def build_fact(
    *,
    patient_id: str,
    concept_id: str,
    kind: FactKind | str,
    assertion: str,
    valid_precision: TimePrecision | str,
    recorded_at: datetime,
    doc_id: str,
    extractor: str,
    run_id: str,
    label_role: LabelRole | str,
    schema_version: int,
    value: Any = None,
    unit: str | None = None,
    original_value: str | None = None,
    original_unit: str | None = None,
    reference_range: str | None = None,
    valid_from: datetime | None = None,
    valid_to: datetime | None = None,
    subject: str = "patient",
    relation: str | None = None,
    span: tuple[int, int] | None = None,
    confidence: float | None = None,
    cites: list[str] | None = None,
    flags: list[str] | None = None,
    attributes: dict[str, Any] | None = None,
) -> Fact:
    if (FactKind(kind) not in INTERVAL_KINDS and TimePrecision(valid_precision) in (TimePrecision.DAY, TimePrecision.EXACT)
            and not (valid_from and valid_to and valid_to < valid_from)):
        valid_to = None  # a precisely timed point has no window
    fid = fact_id_for(patient_id, concept_id, subject, value, valid_from, doc_id, span)
    return Fact(
        fact_id=fid,
        patient_id=patient_id,
        concept_id=concept_id,
        schema_version=schema_version,
        kind=FactKind(kind),
        subject=subject,
        relation=relation,
        assertion=assertion,
        value=value,
        unit=unit,
        original_value=original_value,
        original_unit=original_unit,
        reference_range=reference_range,
        valid_from=valid_from,
        valid_to=valid_to,
        valid_precision=TimePrecision(valid_precision),
        recorded_at=recorded_at,
        provenance=Provenance(doc_id=doc_id, span=span, extractor=extractor, run_id=run_id, confidence=confidence,
                              cites=cites or []),
        label_role=LabelRole(label_role),
        flags=sorted(set(flags or [])),
        attributes=attributes or {},
    )
