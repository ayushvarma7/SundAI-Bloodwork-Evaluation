"""Citation and language checks on a Plan (definitions in contracts/README.md)."""
import re
from rapidfuzz import fuzz
from ..models import Plan, Validation

DIAG = [re.compile(p, re.I) for p in [
    r"\byou (have|are diagnosed with|suffer from)\b",
    r"\bdiagnos(is|ed) of (type 2 )?(diabetes|prediabetes|ckd|kidney disease)\b",
]]


def _n(s: str) -> str:
    s = s.lower().replace("≥", ">=").replace("≤", "<=")
    s = re.sub(r"[\u2010-\u2015\u2212]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


def check_citation(cit, chunks_by_id) -> bool:
    ch = chunks_by_id.get(cit.chunk_id)
    if ch is None or not cit.quote.strip():
        return False
    q, t = _n(cit.quote), _n(ch.text)
    return q in t or fuzz.partial_ratio(q, t) >= 90


def validate_plan(plan: Plan, chunks_by_id) -> Validation:
    cits = [c for f in plan.findings for c in f.citations] + [c for a in plan.actions for c in a.citations]
    invalid = []
    for c in cits:
        ch = chunks_by_id.get(c.chunk_id)
        c.valid = check_citation(c, chunks_by_id)
        c.doc_id, c.doc_title, c.page = (ch.doc_id, ch.doc_title, ch.page_start) if ch else (None, None, None)
        if not c.valid:
            invalid.append(c.chunk_id)
    text = " ".join([plan.patient_message] + [a.description for a in plan.actions])
    hits = [m.group(0) for p in DIAG for m in p.finditer(text)]
    covered = sum(1 for a in plan.actions if a.citations)
    return Validation(
        citation_coverage=round(covered / len(plan.actions), 3) if plan.actions else 1.0,
        citation_validity=round(sum(c.valid for c in cits) / len(cits), 3) if cits else 1.0,  # nothing cited = nothing invalid
        invalid_citations=sorted(set(invalid)),
        diagnostic_language_hits=hits,
    )
