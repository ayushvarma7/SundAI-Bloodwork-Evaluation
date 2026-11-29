"""Run a role prompt over an evidence pack and turn the LLM output into a contract Plan."""
from datetime import date, timedelta

from .. import storage
from ..config import settings
from ..llm import call_structured
from ..llm_schemas import LLMPlan
from ..models import (PRIORITY_ORDER, Action, Analysis, Chunk, Citation, Finding, PatientCase,
                      Plan, Usage, Validation, now)
from .render import render_context
from .retrieve import evidence_pack
from .validate import validate_plan


def prompt(name: str) -> str:
    return (settings.prompts_dir / name).read_text()


def to_plan(llm_plan: LLMPlan, case: PatientCase) -> Plan:
    base = case.panel_date or date.today()
    ordered = sorted(enumerate(llm_plan.actions), key=lambda t: (PRIORITY_ORDER[t[1].priority], t[0]))
    actions = []
    for rank, (_, a) in enumerate(ordered, start=1):
        days = None if a.timeframe_days is None else max(0, min(1825, a.timeframe_days))
        actions.append(Action(
            rank=rank, action_type=a.action_type, target=a.target, target_detail=a.target_detail,
            description=a.description, priority=a.priority, timeframe_days=days,
            due_date=base + timedelta(days=days) if days is not None else None,
            rationale=a.rationale,
            citations=[Citation(chunk_id=c.chunk_id, quote=c.quote) for c in a.citations],
        ))
    findings = [
        Finding(biomarker=f.biomarker, value=f.value, unit=f.unit, status=f.status,
                interpretation=f.interpretation,
                citations=[Citation(chunk_id=c.chunk_id, quote=c.quote) for c in f.citations])
        for f in llm_plan.findings
    ]
    return Plan(summary=llm_plan.summary, findings=findings, actions=actions,
                patient_message=llm_plan.patient_message, uncertainty_notes=llm_plan.uncertainty_notes)


async def run_role(case: PatientCase, chunks: list[Chunk], role_instruction: str,
                   suffix: str = "Write the follow-up plan now.") -> tuple[Plan, Validation, Usage]:
    context = render_context(case, chunks)
    instruction = "ROLE INSTRUCTIONS:\n" + role_instruction + "\n\n" + suffix
    llm_plan, usage = await call_structured(system=prompt("base_system.md"), context=context,
                                            instruction=instruction, schema=LLMPlan)
    plan = to_plan(llm_plan, case)
    validation = validate_plan(plan, {c.chunk_id: c for c in chunks})
    return plan, validation, usage


def analyses_dir(case_id: str):
    return settings.storage_dir / "analyses" / case_id


async def analyze_case(case: PatientCase, chunks: list[Chunk] | None = None) -> Analysis:
    """Reference plan for a case. Default: deterministic guideline rules (no API key needed).
    ANALYSIS_MODE=llm switches back to the Claude reference analyst."""
    if settings.analysis_mode == "rules":
        from .rules_plan import analyze_case_rules
        return analyze_case_rules(case)
    chunks = chunks if chunks is not None else evidence_pack(case)
    plan, validation, usage = await run_role(case, chunks, prompt("reference_analyst.md"))
    analysis = Analysis(
        analysis_id=storage.new_id("an"), case_id=case.case_id, created_at=now(),
        model="mock" if settings.mock_llm else settings.model, plan=plan, evidence=chunks,
        validation=validation, usage=usage, disclaimer=settings.disclaimer,
    )
    storage.write_json(storage.path("analyses", case.case_id, f"{analysis.analysis_id}.json"), analysis)
    return analysis


def latest_analysis(case_id: str) -> Analysis | None:
    files = sorted(analyses_dir(case_id).glob("*.json")) if analyses_dir(case_id).exists() else []
    return Analysis(**storage.read_json(files[-1])) if files else None
