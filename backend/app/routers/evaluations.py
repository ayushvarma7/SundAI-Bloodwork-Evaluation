from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from ..evaluation.doctors import DOCTORS
from ..evaluation.runner import RUNS, start_run
from ..models import Doctor, EvaluationRequest, EvaluationRun, EvaluationRunSummary

router = APIRouter(tags=["evaluations"])


@router.get("/doctors", response_model=list[Doctor])
def list_doctors() -> list[Doctor]:
    return DOCTORS


@router.get("/evaluations", response_model=list[EvaluationRunSummary])
def list_evaluations() -> list[EvaluationRunSummary]:
    return [r.summary() for r in sorted(RUNS.values(), key=lambda r: r.created_at, reverse=True)]


@router.post("/evaluations", response_model=EvaluationRunSummary, status_code=202)
async def start_evaluation(req: EvaluationRequest) -> JSONResponse:
    run = start_run(req)
    return JSONResponse(status_code=202, content=run.summary().model_dump(mode="json"))


@router.get("/evaluations/{run_id}", response_model=EvaluationRun)
def get_evaluation(run_id: str) -> EvaluationRun:
    run = RUNS.get(run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run
