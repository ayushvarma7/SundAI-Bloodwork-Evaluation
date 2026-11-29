import json

from fastapi import APIRouter, HTTPException, Request

from ..cases.ingest import all_cases, ingest_any, load_case
from ..llm import LLMError
from ..models import Analysis, CaseSummary, IngestResponse, PatientCase
from ..rag.generate import analyses_dir, analyze_case, latest_analysis

router = APIRouter(tags=["cases"])


@router.get("/cases", response_model=list[CaseSummary])
def list_cases() -> list[CaseSummary]:
    return [CaseSummary(case_id=c.case_id, label=c.label, source=c.source, n_labs=len(c.labs),
                        has_analysis=analyses_dir(c.case_id).exists() and any(analyses_dir(c.case_id).glob("*.json")),
                        created_at=c.created_at)
            for c in all_cases()]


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
