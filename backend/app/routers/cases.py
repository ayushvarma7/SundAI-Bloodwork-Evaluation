import json

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request

from ..cases.ingest import all_cases, ingest_any, load_case
from ..llm import LLMError
from ..models import Analysis, CasePage, CaseSummary, IngestResponse, PatientCase
from ..rag.generate import analyses_dir, analyze_case, latest_analysis

router = APIRouter(tags=["cases"])


@router.get("/cases", response_model=list[CaseSummary])
def list_cases() -> list[CaseSummary]:
    return [CaseSummary(case_id=c.case_id, label=c.label, source=c.source, n_labs=len(c.labs),
                        has_analysis=analyses_dir(c.case_id).exists() and any(analyses_dir(c.case_id).glob("*.json")),
                        created_at=c.created_at)
            for c in all_cases()]


FEATURED_PREFIX = "syn-normal_pre_dm-"  # the starred fit -> prediabetic -> diabetic journey


def _summary(c: PatientCase) -> CaseSummary:
    d = analyses_dir(c.case_id)
    return CaseSummary(case_id=c.case_id, label=c.label, source=c.source, n_labs=len(c.labs),
                       has_analysis=d.exists() and any(d.glob("*.json")), created_at=c.created_at)


def _dataset(c: PatientCase) -> str:
    if c.case_id.startswith("syn-"):
        return "synthetic"
    if c.source.startswith("nhanes"):
        return "nhanes"
    return "other"


@router.get("/cases/page", response_model=CasePage)
def page_cases(offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), q: str = "",
               dataset: Literal["all", "featured", "nhanes", "synthetic", "other"] = "all") -> CasePage:
    """One page of case summaries, searched and filtered on the server (featured journey first)."""
    needle = q.strip().lower()
    hits = [c for c in all_cases() if not needle or needle in c.label.lower() or needle in c.case_id.lower()]
    counts = {"all": len(hits), "featured": 0, "nhanes": 0, "synthetic": 0, "other": 0}
    for c in hits:
        counts[_dataset(c)] += 1
        counts["featured"] += c.case_id.startswith(FEATURED_PREFIX)
    if dataset == "featured":
        rows = [c for c in hits if c.case_id.startswith(FEATURED_PREFIX)]
    elif dataset != "all":
        rows = [c for c in hits if _dataset(c) == dataset]
    else:
        rows = hits
    rows = sorted(rows, key=lambda c: not c.case_id.startswith(FEATURED_PREFIX))  # stable: keeps newest-first within groups
    return CasePage(items=[_summary(c) for c in rows[offset:offset + limit]], total=len(rows),
                    offset=offset, limit=limit, counts=counts)


@router.post("/cases", response_model=IngestResponse, status_code=201)
async def ingest_cases(request: Request) -> IngestResponse:
    try:
        payload = json.loads(await request.body())
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise HTTPException(400, f"Invalid JSON: {e}")
    cases, warnings = await ingest_any(payload)
    if not cases:
        raise HTTPException(400, "No cases could be built: " + "; ".join(warnings or ["empty payload"]))
    return IngestResponse(cases=cases, warnings=warnings)


@router.get("/cases/{case_id}", response_model=PatientCase)
def get_case(case_id: str) -> PatientCase:
    case = load_case(case_id)
    if case is None:
        raise HTTPException(404, "case not found")
    return case


@router.post("/cases/{case_id}/analyze", response_model=Analysis)
async def analyze(case_id: str) -> Analysis:
    case = load_case(case_id)
    if case is None:
        raise HTTPException(404, "case not found")
    try:
        return await analyze_case(case)
    except LLMError as e:
        raise HTTPException(502, str(e))


@router.get("/cases/{case_id}/analysis", response_model=Analysis)
def get_analysis(case_id: str) -> Analysis:
    if load_case(case_id) is None:
        raise HTTPException(404, "case not found")
    analysis = latest_analysis(case_id)
    if analysis is None:
        raise HTTPException(404, "no analysis yet")
    return analysis
