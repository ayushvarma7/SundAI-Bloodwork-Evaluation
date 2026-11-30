"""Human clinician in the loop: a real clinician's own plan and 1-5 ratings of each AI plan, per run case."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from .. import storage
from ..evaluation.runner import RUNS
from ..models import ClinicianReview, ClinicianReviewIn

router = APIRouter(tags=["clinician"])


def _check(run_id: str, case_id: str):
    run = RUNS.get(run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    if not any(c.case_id == case_id for c in run.cases):
        raise HTTPException(404, "case not in this run")
    return run


def _file(run_id: str, case_id: str):
    # ids are validated against the in-memory run above, so they are safe as path parts
    return storage.path("clinician", run_id, f"{case_id}.json")


@router.get("/evaluations/{run_id}/clinician", response_model=list[ClinicianReview])
def list_reviews(run_id: str) -> list[ClinicianReview]:
    run = RUNS.get(run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    out = []
    for c in run.cases:
        data = storage.read_json(_file(run_id, c.case_id))
        if data:
            out.append(ClinicianReview.model_validate(data))
    return out


@router.get("/evaluations/{run_id}/cases/{case_id}/clinician", response_model=ClinicianReview)
def get_review(run_id: str, case_id: str) -> ClinicianReview:
    _check(run_id, case_id)
    data = storage.read_json(_file(run_id, case_id))
    if not data:
        raise HTTPException(404, "no clinician review yet")
    return ClinicianReview.model_validate(data)


@router.put("/evaluations/{run_id}/cases/{case_id}/clinician", response_model=ClinicianReview)
def save_review(run_id: str, case_id: str, body: ClinicianReviewIn) -> ClinicianReview:
    run = _check(run_id, case_id)
    case = next(c for c in run.cases if c.case_id == case_id)
    known = {p.doctor_id for p in case.doctor_plans} | {"consensus"}
    bad = [r.plan_id for r in body.ratings if r.plan_id not in known]
    if bad:
        raise HTTPException(422, f"unknown plan_id: {', '.join(bad)}")
    review = ClinicianReview(**body.model_dump(), run_id=run_id, case_id=case_id,
                             updated_at=datetime.now(timezone.utc))
    storage.write_json(_file(run_id, case_id), review)
    return review


@router.delete("/evaluations/{run_id}/cases/{case_id}/clinician", status_code=204)
def delete_review(run_id: str, case_id: str) -> None:
    _check(run_id, case_id)
    _file(run_id, case_id).unlink(missing_ok=True)
