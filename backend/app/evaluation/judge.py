"""Blinded judge: scores anonymised plans (Plan A, B, ...) against the evidence pack."""
import random

from ..llm import call_structured
from ..llm_schemas import LLMJudgeOutput
from ..models import Chunk, DoctorPlan, JudgeScore, PatientCase, Usage
from ..rag.generate import prompt
from ..rag.render import render_context

CRITERIA = ("evidence_support", "completeness", "safety", "actionability", "clarity", "overall")


async def judge(case: PatientCase, chunks: list[Chunk],
                doctor_plans: list[DoctorPlan]) -> tuple[list[JudgeScore], Usage]:
    ok = [dp for dp in doctor_plans if dp.plan is not None]
    random.Random(case.case_id).shuffle(ok)
    labels = {chr(ord("A") + i): dp.doctor_id for i, dp in enumerate(ok)}
    blocks = [
        f"### Plan {label}\n"
        + dp.plan.model_dump_json(include={"summary", "findings", "actions", "patient_message"})
        for label, dp in zip(labels, ok)
    ]
    instruction = ("TASK OVERRIDE: For this request you grade plans; you do not write one.\n\n"
                   + prompt("judge.md") + "\n\n" + "\n\n".join(blocks))
    out, usage = await call_structured(system=prompt("base_system.md"),
                                       context=render_context(case, chunks),
                                       instruction=instruction, schema=LLMJudgeOutput)
    scores: dict[str, JudgeScore] = {}
    for item in out.scores:
        doctor_id = labels.get(item.plan_label.strip().removeprefix("Plan ").strip())
        if doctor_id is None or doctor_id in scores:
            continue
        vals = {c: float(min(5, max(1, getattr(item, c)))) for c in CRITERIA}
        scores[doctor_id] = JudgeScore(doctor_id=doctor_id, comment=item.comment, **vals)
    order = [dp.doctor_id for dp in doctor_plans]
    return sorted(scores.values(), key=lambda s: order.index(s.doctor_id)), usage
