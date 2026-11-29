"""Background evaluation runs: reference + 5 doctors + judge + consensus + metrics per case."""
import asyncio
import logging

from fastapi import HTTPException

from .. import storage
from ..cases.ingest import all_cases, case_exists, load_case
from ..config import settings
from ..models import (CaseMetrics, CaseResult, Disagreement, DoctorPlan, EvaluationRequest,
                      EvaluationRun, Progress)
from ..rag.generate import analyze_case, run_role
from ..rag.retrieve import evidence_pack
from .consensus import consensus
from .doctors import DOCTOR_BY_ID, DOCTORS, doctor_prompt
from .judge import judge
from .metrics import build_report, case_metrics

log = logging.getLogger("runner")

RUNS: dict[str, EvaluationRun] = {}
_TASKS: set[asyncio.Task] = set()


def _run_path(run_id: str):
    return storage.path("runs", f"{run_id}.json")


def save(run: EvaluationRun) -> None:
    RUNS[run.run_id] = run
    storage.write_json(_run_path(run.run_id), run)


def load_runs() -> None:
    """Load persisted runs; anything left queued/running was interrupted by a restart."""
    RUNS.clear()
    for data in storage.list_json(settings.storage_dir / "runs"):
        run = EvaluationRun(**data)
        if run.status in ("queued", "running"):
            run.status = "error"
            run.errors.append("interrupted by server restart")
            save(run)
        RUNS[run.run_id] = run


def start_run(req: EvaluationRequest) -> EvaluationRun:
    case_ids = req.case_ids or [c.case_id for c in all_cases()]
    unknown = [c for c in case_ids if not case_exists(c)]
    if not case_ids or unknown:
        raise HTTPException(400, f"Unknown or no cases: {unknown or 'no cases stored'}")
    if len(case_ids) > settings.max_cases_per_run:
        raise HTTPException(400, f"Too many cases for one doctor-panel run ({len(case_ids)}); select at most "
                                 f"{settings.max_cases_per_run} (each case costs ~8 LLM calls). "
                                 "Set MAX_CASES_PER_RUN to raise the limit.")
    doctor_ids = req.doctor_ids or [d.doctor_id for d in DOCTORS]
    bad = [d for d in doctor_ids if d not in DOCTOR_BY_ID]
    if bad:
        raise HTTPException(400, f"Unknown doctor_ids: {bad}")
    run = EvaluationRun(
        run_id=storage.new_id("run"), n_cases=len(case_ids),
        progress=Progress(done=0, total=len(case_ids)), request=req,
        cases=[CaseResult(case_id=c, case_label=load_case(c).label) for c in case_ids],
    )
    save(run)
    task = asyncio.create_task(_execute(run, doctor_ids))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return run


async def _doctor(case, chunks, doctor_id: str) -> DoctorPlan:
    try:
        plan, validation, usage = await run_role(case, chunks, doctor_prompt(doctor_id))
        return DoctorPlan(doctor_id=doctor_id, plan=plan, validation=validation, usage=usage)
    except Exception as e:  # one doctor failing must not fail the case
        log.warning("doctor %s failed on %s: %s", doctor_id, case.case_id, e)
        return DoctorPlan(doctor_id=doctor_id, error=str(e))


async def _run_case(run: EvaluationRun, cr: CaseResult, doctor_ids: list[str]) -> None:
    case = load_case(cr.case_id)
    chunks = evidence_pack(case)

    # 1. reference first: it writes the prompt cache the other calls reuse
    reference = await analyze_case(case, chunks)
    cr.reference = reference
    run.usage = run.usage.add(reference.usage)
    save(run)

    # 2. doctors in parallel
    cr.doctor_plans = list(await asyncio.gather(*(_doctor(case, chunks, d) for d in doctor_ids)))
    for dp in cr.doctor_plans:
        run.usage = run.usage.add(dp.usage)
    save(run)

    # 3. judge + consensus in parallel (failures recorded, case continues)
    ok = [dp for dp in cr.doctor_plans if dp.plan is not None]
    jobs = {}
    if run.request.include_judge and len(ok) >= 2:
        jobs["judge"] = judge(case, chunks, cr.doctor_plans)
    if run.request.include_consensus and ok:
        jobs["consensus"] = consensus(case, chunks, cr.doctor_plans)
    results = await asyncio.gather(*jobs.values(), return_exceptions=True)
    for name, res in zip(jobs, results):
        if isinstance(res, Exception):
            run.errors.append(f"{cr.case_id}: {name} failed: {res}")
        elif name == "judge":
            cr.judge, usage = res
            run.usage = run.usage.add(usage)
        else:
            cr.consensus, _, usage = res
            run.usage = run.usage.add(usage)

    # 4. metrics
    expected = ({f"{a.action_type}:{a.target}" for a in case.expected_actions}
                if case.expected_actions else None)
    metrics, disagreements = case_metrics(reference.plan, {dp.doctor_id: dp.plan for dp in ok}, expected)
    cr.metrics = CaseMetrics(**metrics)
    cr.disagreements = [Disagreement(**d) for d in disagreements]


async def _execute(run: EvaluationRun, doctor_ids: list[str]) -> None:
    try:
        run.status = "running"
        save(run)
        for cr in run.cases:
            cr.status = "running"
            save(run)
            try:
                await _run_case(run, cr, doctor_ids)
                cr.status = "done"
            except Exception as e:
                log.exception("case %s failed", cr.case_id)
                cr.status, cr.error = "error", str(e)
            run.progress.done += 1
            save(run)
        run.report = build_report(run, DOCTORS)
        run.status = "done" if any(c.status == "done" for c in run.cases) else "error"
        save(run)
        log.info("run %s finished: %s, $%.2f", run.run_id, run.status, run.usage.est_cost_usd)
    except Exception as e:
        log.exception("run %s crashed", run.run_id)
        run.status = "error"
        run.errors.append(str(e))
        save(run)
