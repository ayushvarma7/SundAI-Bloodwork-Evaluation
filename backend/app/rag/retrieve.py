"""Case -> search queries -> evidence pack (list of chunks)."""
from ..config import settings
from ..corpus.index import INDEX
from ..llm import LLMError
from ..models import Chunk, PatientCase


def build_queries(case: PatientCase) -> list[str]:
    L = {lab.name: lab.value for lab in case.labs}
    p = case.patient
    dm = p.has_diabetes is True
    q: list[str] = []
    a1c, fpg = L.get("hba1c"), L.get("fasting_glucose")

    if a1c is not None and not dm:
        q.append(f"HbA1c {a1c:g}% diagnosis diabetes prediabetes threshold 6.5 5.7 confirm repeat testing")
    if a1c is not None and dm:
        q.append(f"HbA1c {a1c:g}% glycemic target goal type 2 diabetes monitoring every 3 months intensify treatment")
        q.append("individualized HbA1c goal older adults hypoglycemia")
    if fpg is not None:
        q.append(f"fasting plasma glucose {fpg:g} mg/dL impaired fasting glucose 100 126 diabetes diagnosis")
    if (a1c is not None and 5.7 <= a1c < 6.5) or (fpg is not None and 100 <= fpg < 126):
        q.append("prediabetes lifestyle intervention Diabetes Prevention Program metformin prevention")
    if "uacr" in L or dm:
        q.append("urine albumin creatinine ratio albuminuria 30 mg/g confirm two of three samples "
                 "chronic kidney disease diabetes annual screening")
    if "egfr" in L:
        q.append(f"eGFR {L['egfr']:g} chronic kidney disease diabetes kidney function monitoring")
    if "ldl_c" in L or dm:
        q.append("statin therapy LDL cholesterol diabetes cardiovascular risk")
    tg, hdl = L.get("triglycerides"), L.get("hdl_c")
    if tg is not None and tg >= 500:
        q.append("severe hypertriglyceridemia pancreatitis triglycerides 500")
    elif (tg is not None and tg >= 150) or (hdl is not None and hdl < 40):
        q.append("triglycerides HDL metabolic syndrome insulin resistance diabetes risk")
    if (p.sbp or 0) >= 130 or (p.dbp or 0) >= 80:
        q.append("blood pressure target 130/80 type 2 diabetes")
    asian = "asian" in (p.race_ethnicity or "").lower()
    if p.bmi is not None and p.bmi >= (23 if asian else 25):
        q.append("BMI overweight obesity screening type 2 diabetes Asian Americans lower BMI cut point weight loss")
    glycemic_abnormal = (a1c is not None and a1c >= 5.7) or (fpg is not None and fpg >= 100)
    if not glycemic_abnormal and not dm:
        q.append("screening interval type 2 diabetes normal results rescreen every 3 years")
    return q


def evidence_pack(case: PatientCase) -> list[Chunk]:
    if not INDEX.ready:
        raise LLMError("Evidence index is empty: add PDFs to backend/corpus/papers and run `make corpus`")
    best: dict[str, float] = {}
    per_query_top: list[str] = []
    chunks: dict[str, Chunk] = {}
    for query in build_queries(case):
        hits = INDEX.search(query, settings.retrieval_per_query)
        if hits:
            per_query_top.append(hits[0].chunk.chunk_id)
        for h in hits:
            chunks[h.chunk.chunk_id] = h.chunk
            best[h.chunk.chunk_id] = max(best.get(h.chunk.chunk_id, 0.0), h.score)

    chosen: list[str] = []
    per_doc: dict[str, int] = {}

    def take(cid: str) -> None:
        doc = chunks[cid].doc_id
        if cid in chosen or len(chosen) >= settings.evidence_max_chunks:
            return
        if per_doc.get(doc, 0) >= settings.evidence_max_per_doc:
            return
        chosen.append(cid)
        per_doc[doc] = per_doc.get(doc, 0) + 1

    for cid in per_query_top:                       # every query contributes its best hit
        take(cid)
    for cid in sorted(best, key=lambda c: best[c], reverse=True):
        take(cid)
    return sorted((chunks[c] for c in chosen), key=lambda c: (c.doc_id, c.page_start, c.chunk_id))
