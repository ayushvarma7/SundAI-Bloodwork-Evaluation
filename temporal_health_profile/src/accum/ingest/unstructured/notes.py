"""LLM extraction of typed facts from free text (Phase 8, design B; see ADR-002).

One structured-output call per document. The JSON schema is generated from the live registry, so a newly
activated concept is extractable with no code change (test D3). Assertion, subject/relation, the evidence quote
and verbatim time expressions are explicit output fields; everything after the call is deterministic:
grounding, unit normalization, time resolution, span location, schema proposals.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from accum import config, units
from accum.factory import build_fact
from accum.grounding import Grounder
from accum.ids import run_id as new_run_id
from accum.models import INTERVAL_KINDS, Fact, FactKind, LabelRole, RawDocument, TimePrecision, utc
from accum.reconcile import Correction
from accum.registry.shapes import parse_field
from accum.registry.store import Concept, FieldProposal
from accum.timeparse import TimeWindow, resolve, window_for_document

EXTRACTOR = "notes_llm@1"
BACKFILL_EXTRACTOR = "backfill@1"

_NULLABLE_STR = {"anyOf": [{"type": "string"}, {"type": "null"}]}
_NULLABLE_NUM = {"anyOf": [{"type": "number"}, {"type": "null"}]}
_KV = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {"key": {"type": "string"}, "value": {"type": "string"}},
        "required": ["key", "value"],
        "additionalProperties": False,
    },
}

SYSTEM_PROMPT = """You extract structured clinical facts from one health document for a patient record that tracks \
time precisely. You are given a catalogue of concepts (id, kind, value fields, description). Output every fact \
the document states, mapped to the catalogue, and list anything clinically meaningful that has no fitting concept \
under "unmapped".

How to read the document:
- assertion: "present" when stated as true, "absent" when explicitly denied, negative or tolerated without \
reaction ("denies chest pain", "no rash", "no known X"), "possible" when suspected or borderline. Never infer \
absence from silence: if the document does not mention something, output nothing for it.
- subject: "family_member" with a relation ("mother", "maternal aunt") for family history; those findings are \
not the patient's. "patient" otherwise.
- evidence: copy the shortest exact substring of the document that states the fact, character for character.
- time_expression: copy the words that say when the fact started or happened, verbatim ("since March", \
"a few years ago", "over the weekend", "in July", "2023-08-14", "from age 20", "in 2023"). Use null when the \
document gives no time; the document date is then used. end_time_expression: verbatim words for when a state \
ended ("until 2019"), else null.
- Values: measurements go in value_number with the unit exactly as written. Other value fields go in \
value_fields as key/value pairs using only the keys listed for that concept (for example medication: \
name, dose, frequency). Use generic lower-case names for drugs and conditions.
- A dose change is a new medication fact with the new dose. A statement that an earlier entry was wrong \
("entered in error") is a correction: set is_correction true on a fact naming the corrected item, and do not \
also output the wrong item as present.
- Map to a concept only when it truly means the same thing. A rare or specific finding (e.g. "skin \
hyperextensibility", "Beighton score 7/9", a device metric) must NOT be mapped to a broader or merely related \
concept (e.g. joint pain); put it under unmapped instead, with a precise name, a one-sentence description, its \
kind and, if you are confident, its HPO id.
- Do not compute, interpret or flag anything (no risk scores, no "high"/"low"). Record what was written.
"""


@dataclass
class ExtractionOutput:
    facts: list[Fact] = field(default_factory=list)
    corrections: list[Correction] = field(default_factory=list)
    proposals: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    run_id: str = ""
    raw: dict | None = None


def _value_keys(c: Concept) -> list[str]:
    return list(c.value_type.keys())


def _status_only(c: Concept) -> bool:
    vt = c.value_type
    return set(vt) == {"status"} and set(parse_field(vt["status"])["enum"] or []) <= {"present", "absent", "unknown"}


def catalogue(concepts: list[Concept]) -> str:
    lines = []
    for c in sorted(concepts, key=lambda c: c.concept_id):
        fields = ", ".join(f"{k}:{v}" if not isinstance(v, list) else f"{k}:[{'|'.join(map(str, v))}]" for k, v in c.value_type.items())
        alias = f" (aka {', '.join(c.aliases[:6])})" if c.aliases else ""
        unit = f" canonical unit {c.canonical_unit};" if c.canonical_unit else ""
        lines.append(f"- {c.concept_id} [{c.kind.value}] {c.name}{alias}. Fields: {fields};{unit} {c.description.strip()}")
    return "\n".join(lines)


def extraction_schema(concepts: list[Concept]) -> dict[str, Any]:
    ids = sorted(c.concept_id for c in concepts)
    fact = {
        "type": "object",
        "properties": {
            "concept_id": {"type": "string", "enum": ids},
            "assertion": {"type": "string", "enum": ["present", "absent", "possible"]},
            "subject": {"type": "string", "enum": ["patient", "family_member"]},
            "relation": _NULLABLE_STR,
            "value_number": _NULLABLE_NUM,
            "unit": _NULLABLE_STR,
            "value_fields": _KV,
            "evidence": {"type": "string"},
            "time_expression": _NULLABLE_STR,
            "end_time_expression": _NULLABLE_STR,
            "is_correction": {"type": "boolean"},
        },
        "required": ["concept_id", "assertion", "subject", "relation", "value_number", "unit", "value_fields",
                     "evidence", "time_expression", "end_time_expression", "is_correction"],
        "additionalProperties": False,
    }
    unmapped = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "description": {"type": "string"},
            "kind": {"type": "string", "enum": ["state", "measurement", "event"]},
            "value_kind": {"type": "string", "enum": ["status", "number", "text"]},
            "assertion": {"type": "string", "enum": ["present", "absent", "possible"]},
            "subject": {"type": "string", "enum": ["patient", "family_member"]},
            "relation": _NULLABLE_STR,
            "value_number": _NULLABLE_NUM,
            "value_text": _NULLABLE_STR,
            "unit": _NULLABLE_STR,
            "scale_max": _NULLABLE_NUM,
            "hpo_id": _NULLABLE_STR,
            "evidence": {"type": "string"},
            "time_expression": _NULLABLE_STR,
            "end_time_expression": _NULLABLE_STR,
        },
        "required": ["name", "description", "kind", "value_kind", "assertion", "subject", "relation", "value_number",
                     "value_text", "unit", "scale_max", "hpo_id", "evidence", "time_expression", "end_time_expression"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"facts": {"type": "array", "items": fact}, "unmapped": {"type": "array", "items": unmapped}},
        "required": ["facts", "unmapped"],
        "additionalProperties": False,
    }


def narrow_schema(concept: Concept) -> dict[str, Any]:
    mention = {
        "type": "object",
        "properties": {
            "assertion": {"type": "string", "enum": ["present", "absent", "possible"]},
            "subject": {"type": "string", "enum": ["patient", "family_member"]},
            "relation": _NULLABLE_STR,
            "value_number": _NULLABLE_NUM,
            "unit": _NULLABLE_STR,
            "value_fields": _KV,
            "evidence": {"type": "string"},
            "time_expression": _NULLABLE_STR,
            "end_time_expression": _NULLABLE_STR,
        },
        "required": ["assertion", "subject", "relation", "value_number", "unit", "value_fields", "evidence",
                     "time_expression", "end_time_expression"],
        "additionalProperties": False,
    }
    return {"type": "object", "properties": {"mentions": {"type": "array", "items": mention}},
            "required": ["mentions"], "additionalProperties": False}


def locate(text: str, evidence: str) -> tuple[int, int] | None:
    if not evidence:
        return None
    i = text.find(evidence)
    if i < 0:
        i = text.lower().find(evidence.lower())
    if i >= 0:
        return (i, i + len(evidence))
    # whitespace-insensitive search
    pattern = r"\s+".join(re.escape(w) for w in evidence.split())
    m = re.search(pattern, text, flags=re.I)
    return (m.start(), m.end()) if m else None


class NotesExtractor:
    def __init__(self, ctx):
        self.ctx = ctx
        self.grounder = Grounder(ctx.registry, ctx.embedder)

    # ------------------------------------------------------------------ prompts

    def _context_lines(self, doc: RawDocument) -> list[str]:
        lines = [f"Document type: {doc.doc_type}",
                 f"Document date: {doc.authored_at.date().isoformat() if doc.authored_at else 'unknown'}"]
        if doc.reply_to:
            q = self.ctx.factstore.find_any(doc.reply_to, doc.patient_id)
            if q:
                payload = q[-1].value if isinstance(q[-1].value, dict) else {}
                lines.append("This document is the patient's answer to a question from the care team: "
                             f"\"{payload.get('text', '')}\". Interpret short answers in light of that question"
                             + (f" (it concerns: {', '.join(payload.get('concept_ids', []))})." if payload.get("concept_ids") else "."))
        return lines

    def _call(self, system: str, user: str, schema: dict, mode: str | None) -> dict:
        return self.ctx.llm.complete_json(system=system, user=user, schema=schema, mode=mode,
                                          prompt_version=EXTRACTOR, registry_version=self.ctx.registry.version)

    # ------------------------------------------------------------------ full extraction

    def extract(self, doc: RawDocument, *, at: datetime | None = None, mode: str | None = None) -> ExtractionOutput:
        text = self.ctx.rawstore.text(doc.doc_id)
        live = self.ctx.registry.live()
        user = "\n".join([
            *self._context_lines(doc),
            "",
            "Concept catalogue:",
            catalogue(live),
            "",
            "Document:",
            "<<<",
            text,
            ">>>",
        ])
        data = self._call(SYSTEM_PROMPT, user, extraction_schema(live), mode)
        return self.from_llm(doc, text, data, at=at or doc.received_at)

    def from_llm(self, doc: RawDocument, text: str, data: dict, *, at: datetime,
                 extractor: str = EXTRACTOR) -> ExtractionOutput:
        out = ExtractionOutput(run_id=new_run_id("notes"), raw=data)
        dob = self._dob(doc, data)
        for item in data.get("facts", []):
            concept = self.ctx.registry.get(item["concept_id"])
            if concept is None or not concept.is_live:
                out.notes.append(f"unknown or retired concept {item['concept_id']}")
                continue
            if item.get("is_correction"):
                fields = {kv["key"]: kv["value"] for kv in item.get("value_fields", [])}
                out.corrections.append(Correction(
                    patient_id=doc.patient_id, concept_id=concept.concept_id,
                    item_key=(fields.get("name") or "").strip().lower() or None, subject=item.get("subject", "patient"),
                    authored_at=doc.authored_at, doc_id=doc.doc_id, note=item.get("evidence", "")))
                continue
            f = self._fact(doc, text, concept, item, at=at, run_id=out.run_id, dob=dob, extractor=extractor)
            if f is not None:
                out.facts.append(f)
        self._handle_unmapped(doc, text, data.get("unmapped", []), out, at=at, dob=dob)
        return out

    def _dob(self, doc: RawDocument, data: dict) -> datetime | None:
        for item in data.get("facts", []):
            if item.get("concept_id") == "c.date_of_birth":
                fields = {kv["key"]: kv["value"] for kv in item.get("value_fields", [])}
                v = fields.get("value") or item.get("evidence")
                m = re.search(r"\d{4}-\d{2}-\d{2}", v or "")
                if m:
                    return utc(m.group(0))
        for f in self.ctx.factstore.versions(doc.patient_id):
            if f.concept_id == "c.date_of_birth" and isinstance(f.value, str):
                m = re.search(r"\d{4}-\d{2}-\d{2}", f.value)
                if m:
                    return utc(m.group(0))
        return None

    # ------------------------------------------------------------------ fact construction

    def _times(self, doc: RawDocument, kind: FactKind, start_expr: str | None, end_expr: str | None,
               dob: datetime | None) -> tuple[datetime | None, datetime | None, TimePrecision, list[str], datetime | None]:
        flags: list[str] = []
        ref = doc.authored_at
        explicit_end = None
        w: TimeWindow | None = resolve(start_expr, ref, dob) if start_expr else None
        if start_expr and w is None:
            flags.append("time_unresolved")
        if w is None:
            w = window_for_document(ref, doc.authored_precision)
            if kind not in INTERVAL_KINDS and w.end is None and w.start is not None:
                w = TimeWindow(w.start, w.start + timedelta(days=1), w.precision)
        start, end, precision = w.start, w.end, w.precision
        if kind in INTERVAL_KINDS:
            # For a state, the expression gives the start; the window end is not an end of the state.
            end = None
            if start_expr and w.start is None and w.end is not None:  # "until 2019" alone
                end = explicit_end = w.end
        if end_expr:
            we = resolve(end_expr, ref, dob)
            if we is None:
                flags.append("time_unresolved")
            else:
                end = we.end or we.start
                explicit_end = end
                if precision in (TimePrecision.DAY, TimePrecision.EXACT) and we.precision not in (
                        TimePrecision.DAY, TimePrecision.EXACT):
                    precision = we.precision
        if start and end and end < start:
            flags.append("time_inconsistent")
            end = explicit_end = None
        return start, end, precision, flags, explicit_end

    def _fact(self, doc, text, concept: Concept, item: dict, *, at, run_id, dob, extractor: str,
              provisional: bool = False) -> Fact | None:
        kind = concept.kind
        flags: list[str] = []
        value: Any = None
        unit = original_value = original_unit = None
        fields = {kv["key"]: kv["value"] for kv in item.get("value_fields", []) if kv.get("key") in concept.value_type}
        if kind == FactKind.MEASUREMENT or (item.get("value_number") is not None and "value" in concept.value_type
                                            and parse_field(concept.value_type["value"])["type"] == "number"):
            if item.get("value_number") is None:
                return None
            n = units.normalize(concept.concept_id, item["value_number"], item.get("unit"), concept.canonical_unit)
            value, unit, original_value, original_unit = n.value, n.unit, n.original_value, n.original_unit
            flags += n.flags
            if unit is None and not n.flags and concept.canonical_unit is None and item.get("unit") is None:
                unit = "{score}" if kind == FactKind.MEASUREMENT else None
        elif _status_only(concept):
            value = None
        elif set(concept.value_type) == {"value"}:
            value = fields.get("value") or item.get("evidence")
        else:
            value = {k: v for k, v in fields.items() if v not in (None, "")} or None
            if isinstance(value, dict) and "name" in value:
                value["name"] = value["name"].strip().lower()
            if isinstance(value, dict) and "age_at_diagnosis" in value:
                try:
                    value["age_at_diagnosis"] = float(value["age_at_diagnosis"])
                except ValueError:
                    pass
        start, end, precision, tflags, explicit_end = self._times(
            doc, kind, item.get("time_expression"), item.get("end_time_expression"), dob)
        flags += tflags
        span = locate(text, item.get("evidence", ""))
        if span is None:
            flags.append("span_not_found")
        if provisional or concept.status == "provisional":
            flags.append("provisional_concept")
        attrs: dict[str, Any] = {}
        if item.get("time_expression"):
            attrs["time_expression"] = item["time_expression"]
        if item.get("end_time_expression"):
            attrs["end_time_expression"] = item["end_time_expression"]
        if kind in INTERVAL_KINDS and explicit_end:
            attrs["explicit_valid_to"] = explicit_end.isoformat()
        subject = item.get("subject") or "patient"
        relation = (item.get("relation") or None) if subject == "family_member" else None
        if subject == "family_member" and not relation:
            relation = "unspecified relative"
        ref_range = None
        m = re.search(r"reference (?:range|interval)\s*:?\s*([^\n]+)", text, flags=re.I)
        if m and kind == FactKind.MEASUREMENT and len([1 for _ in re.finditer(r"Result:", text)]) <= 1:
            ref_range = m.group(1).strip()
        try:
            return build_fact(
                patient_id=doc.patient_id, concept_id=concept.concept_id, kind=kind, assertion=item["assertion"],
                value=value, unit=unit, original_value=original_value, original_unit=original_unit,
                reference_range=ref_range, valid_from=start, valid_to=end, valid_precision=precision,
                recorded_at=at, doc_id=doc.doc_id, extractor=extractor, run_id=run_id,
                label_role=concept.label_role, schema_version=self.ctx.registry.version, subject=subject,
                relation=relation, span=span, flags=flags, attributes=attrs,
            )
        except ValueError as ex:
            return None

    # ------------------------------------------------------------------ unmapped -> grounding / proposals (Phase 9)

    def _handle_unmapped(self, doc, text, items: list[dict], out: ExtractionOutput, *, at, dob) -> None:
        cap = int(config.get("max_proposals_per_doc", 5))
        new_concepts = 0
        for u in items:
            onto = {"hpo": u.get("hpo_id")} if u.get("hpo_id") else {}
            g = self.grounder.ground(u["name"], kind=u["kind"], ontology=onto)
            concept = g.concept
            if concept is None:
                proposal = self._proposal(u, doc, text)
                force = None
                if new_concepts >= cap:
                    force = f"over the per-document proposal cap ({cap})"
                res = self.ctx.registry.add(proposal, created_by=f"extractor:{EXTRACTOR}", reason=f"seen in {doc.doc_id}",
                                            initial_status="provisional", force_review=force)
                out.proposals.append({"name": u["name"], **res.model_dump()})
                if res.status == "provisional":
                    new_concepts += 1
                    concept = self.ctx.registry.get(res.concept_id)
                elif res.status == "rejected" and res.pointer:
                    concept = self.ctx.registry.get(res.pointer)
                else:
                    continue  # review queue: no fact until a reviewer decides (backfill recovers it)
            item = {
                "assertion": u["assertion"], "subject": u["subject"], "relation": u.get("relation"),
                "value_number": u.get("value_number"), "unit": u.get("unit"),
                "value_fields": ([{"key": "value", "value": u["value_text"]}] if u.get("value_text") else []),
                "evidence": u["evidence"], "time_expression": u.get("time_expression"),
                "end_time_expression": u.get("end_time_expression"),
            }
            if concept is not None and concept.kind == FactKind.MEASUREMENT and item["unit"] is None and concept.canonical_unit:
                item["unit"] = concept.canonical_unit
            f = self._fact(doc, text, concept, item, at=at, run_id=out.run_id, dob=dob, extractor=EXTRACTOR)
            if f is not None:
                out.facts.append(f)

    @staticmethod
    def _proposal(u: dict, doc: RawDocument, text: str) -> FieldProposal:
        if u["value_kind"] == "number" or u["kind"] == "measurement":
            vt: dict[str, Any] = {"value": "number", "unit": "optional"}
        elif u["value_kind"] == "text":
            vt = {"value": "string"}
        else:
            vt = {"status": ["present", "absent", "unknown"]}
        scale = {"min": 0, "max": u["scale_max"]} if u.get("scale_max") else None
        unit = units.ucum(u.get("unit")) if u.get("unit") else ("{score}" if u["kind"] == "measurement" else None)
        return FieldProposal(
            name=u["name"], description=u["description"], kind=u["kind"] if u["kind"] != "measurement" else "measurement",
            value_type=vt, canonical_unit=unit, ontology={"hpo": u.get("hpo_id")} if u.get("hpo_id") else {},
            scale=scale, evidence={"doc_id": doc.doc_id, "span": locate(text, u["evidence"]), "text": u["evidence"]},
        )

    # ------------------------------------------------------------------ narrow extraction (Phase 10 backfill)

    def extract_concept(self, doc: RawDocument, concept: Concept, *, run_id: str, at: datetime,
                        mode: str | None = None) -> list[Fact]:
        text = self.ctx.rawstore.text(doc.doc_id)
        system = (
            "You check one health document for a single concept and report every mention of it. "
            "Use assertion absent only for an explicit denial or negative statement about this concept. "
            "If the document does not mention the concept at all, return an empty list: silence is not absence. "
            "Copy evidence as an exact substring and time expressions verbatim; use null when no time is given.\n\n"
            + SYSTEM_PROMPT.split("How to read the document:")[1]
        )
        fields = ", ".join(f"{k}" for k in _value_keys(concept))
        user = "\n".join([
            *self._context_lines(doc),
            f"Concept: {concept.concept_id} [{concept.kind.value}] {concept.name}"
            + (f" (aka {', '.join(concept.aliases)})" if concept.aliases else ""),
            f"Description: {concept.description.strip()}",
            f"Value fields: {fields}",
            "",
            "Document:",
            "<<<",
            text,
            ">>>",
        ])
        data = self._call(system, user, narrow_schema(concept), mode)
        dob = self._dob(doc, {"facts": []})
        facts = []
        for m in data.get("mentions", []):
            f = self._fact(doc, text, concept, m, at=at, run_id=run_id, dob=dob, extractor=BACKFILL_EXTRACTOR)
            if f is not None:
                facts.append(f)
        return facts
