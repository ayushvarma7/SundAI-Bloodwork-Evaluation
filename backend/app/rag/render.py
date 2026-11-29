"""Deterministic prompt context (evidence pack + case). Must not vary between calls: it is the cached prefix."""
import json

from ..models import Chunk, PatientCase


def render_context(case: PatientCase, chunks: list[Chunk]) -> str:
    parts = ["<evidence_pack>"]
    for c in chunks:
        title = c.doc_title[:150].replace('"', "'")
        parts.append(f'<chunk id="{c.chunk_id}" title="{title}" page="{c.page_start}">\n{c.text}\n</chunk>')
    parts.append("</evidence_pack>\n")
    payload = {
        "panel_date": str(case.panel_date) if case.panel_date else None,
        "patient": case.patient.model_dump(),
        "labs": [{"name": l.name, "value": l.value, "unit": l.unit} for l in case.labs],
        "notes": case.notes,
        "additional_fields": json.dumps(case.extra, sort_keys=True, default=str)[:2000] if case.extra else None,
    }
    parts.append("<patient_case>\n" + json.dumps(payload, sort_keys=True, indent=1) + "\n</patient_case>")
    return "\n".join(parts)
