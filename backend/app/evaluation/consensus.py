"""Adjudicator: merges the doctors' plans into one evidence-grounded consensus plan."""
from ..models import Chunk, DoctorPlan, PatientCase, Plan, Usage, Validation
from ..rag.generate import prompt, run_role
from .doctors import DOCTOR_BY_ID


async def consensus(case: PatientCase, chunks: list[Chunk],
                    doctor_plans: list[DoctorPlan]) -> tuple[Plan, Validation, Usage]:
    blocks = [
        f"### {DOCTOR_BY_ID[dp.doctor_id].name}\n"
        + dp.plan.model_dump_json(include={"summary", "actions"})
        for dp in doctor_plans if dp.plan is not None
    ]
    return await run_role(case, chunks, prompt("consensus.md"),
                          suffix="PLANS TO RECONCILE:\n" + "\n\n".join(blocks)
                          + "\n\nWrite the consensus plan now.")
