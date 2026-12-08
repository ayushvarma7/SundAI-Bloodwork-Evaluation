"""Deterministic mapper for `clinician_review` documents (Part 2 changes R1, FB2-FB4). No LLM.

The document is JSON written by act.feedback.writeback.review_document. It becomes:
* one c.clinician_assessment fact per item decision and per hypothesis decision (human evidence, evidence-eligible);
* hypothesis confirm -> c.condition (state) present {name}; rule_out -> c.condition absent {name} with attributes
  {ruled_out_by_clinician, reopen_after, hid, codes}; keep_open -> the assessment fact only;
* fact corrections: entered_in_error -> the fact is retracted (system-time close); wrong_value -> retracted plus a
  corrected fact of the same concept/kind/unit/valid time, with attributes {corrects: <old fact id>}.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from accum import units
from accum.factory import build_fact
from accum.models import Fact, FactKind, LabelRole, RawDocument, TimePrecision, utc

EXTRACTOR = "clinician_review_mapper@1"


@dataclass
class ReviewMapping:
    facts: list[Fact] = field(default_factory=list)
    retractions: list[dict] = field(default_factory=list)   # {fact_id, reason}
    notes: list[str] = field(default_factory=list)


def _believed(ctx, patient_id: str) -> dict[str, Fact]:
    latest: dict[str, Fact] = {}
    for f in ctx.factstore.versions(patient_id):
        if f.fact_id not in latest or f.version > latest[f.fact_id].version:
            latest[f.fact_id] = f
    return latest


def map_review(ctx, doc: RawDocument, text: str, run_id: str, recorded_at: datetime | None = None) -> ReviewMapping:
    data = json.loads(text)
    pid = doc.patient_id
    decided = utc(data.get("decided_at")) or doc.authored_at or doc.received_at
    rec = utc(recorded_at) or doc.received_at
    sv = ctx.registry.version
    out = ReviewMapping()

    def assessment(decision: str, target: str | None, text_: str | None, extra: dict) -> Fact:
        return build_fact(
            patient_id=pid, concept_id="c.clinician_assessment", kind=FactKind.CLINICIAN_ASSESSMENT,
            assertion="present", value={"decision": decision, "target": target, "text": text_},
            valid_from=decided, valid_precision=TimePrecision.EXACT, recorded_at=rec, doc_id=doc.doc_id,
            extractor=EXTRACTOR, run_id=run_id, label_role=LabelRole.CLINICIAN_ACTION, schema_version=sv,
            attributes={"review_run_id": data.get("run_id"), "reviewer_id": data.get("reviewer_id"), **extra},
        )

    for it in data.get("items", []):
        s = it.get("summary") or {}
        txt = it.get("reason") or s.get("text")
        out.facts.append(assessment(it["decision"], s.get("target"), txt,
                                    {"entry_id": it["entry_id"], "label": s.get("label"),
                                     "action_type": s.get("action_type"), "rule_ids": s.get("rule_ids", []),
                                     "edits": it.get("edits")}))

    for h in data.get("hypotheses", []):
        name = h.get("name") or h["hid"]
        out.facts.append(assessment(h["decision"], name, h.get("reason"), {"hid": h["hid"], "codes": h.get("codes")}))
        if h["decision"] == "confirm":
            out.facts.append(build_fact(
                patient_id=pid, concept_id="c.condition", kind=FactKind.STATE, assertion="present",
                value={"name": name}, valid_from=decided, valid_precision=TimePrecision.DAY, recorded_at=rec,
                doc_id=doc.doc_id, extractor=EXTRACTOR, run_id=run_id, label_role=LabelRole.INPUT, schema_version=sv,
                attributes={"confirmed_by_clinician": True, "hid": h["hid"], "codes": h.get("codes")},
            ))
        elif h["decision"] == "rule_out":
            reopen = None
            if h.get("reopen_after_days"):
                reopen = (decided + timedelta(days=int(h["reopen_after_days"]))).date().isoformat()
            out.facts.append(build_fact(
                patient_id=pid, concept_id="c.condition", kind=FactKind.STATE, assertion="absent",
                value={"name": name}, valid_from=decided, valid_precision=TimePrecision.DAY, recorded_at=rec,
                doc_id=doc.doc_id, extractor=EXTRACTOR, run_id=run_id, label_role=LabelRole.INPUT, schema_version=sv,
                attributes={"ruled_out_by_clinician": True, "reopen_after": reopen, "hid": h["hid"],
                            "codes": h.get("codes")},
            ))

    believed = _believed(ctx, pid) if data.get("fact_corrections") else {}
    for c in data.get("fact_corrections", []):
        old = believed.get(c["fact_id"])
        if old is None:
            out.notes.append(f"correction for unknown fact {c['fact_id']} ignored")
            continue
        out.retractions.append({"fact_id": old.fact_id, "reason": c.get("kind", "entered_in_error")})
        if c.get("kind") == "wrong_value":
            concept = ctx.registry.get(old.concept_id)
            canonical = concept.canonical_unit if concept else old.unit
            unit_in = c.get("unit") or old.original_unit or old.unit
            n = units.normalize(old.concept_id, c["correct_value"], unit_in, canonical)
            out.facts.append(build_fact(
                patient_id=pid, concept_id=old.concept_id, kind=old.kind, assertion=old.assertion, value=n.value,
                unit=n.unit, original_value=n.original_value, original_unit=n.original_unit,
                reference_range=old.reference_range, valid_from=old.valid_from, valid_to=old.valid_to,
                valid_precision=old.valid_precision, recorded_at=rec, doc_id=doc.doc_id, extractor=EXTRACTOR,
                run_id=run_id, label_role=old.label_role, schema_version=sv, subject=old.subject,
                relation=old.relation, flags=n.flags, attributes={**old.attributes, "corrects": old.fact_id},
            ))
    return out
