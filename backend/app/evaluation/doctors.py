"""The five doctor personas. MUST equal contracts/examples/doctors.json."""
from ..config import settings
from ..models import Doctor

DOCTORS = [
    Doctor(doctor_id="d1_guideline", name="Guideline Purist", style="By-the-book specialist",
           description="Applies thresholds exactly as written in the evidence; cites every step; confirms before labeling.",
           color="#2563EB"),
    Doctor(doctor_id="d2_busy_pcp", name="Busy Primary Care Physician", style="Pragmatic, time-limited",
           description="15-minute visit mindset: at most three highest-yield actions.", color="#D97706"),
    Doctor(doctor_id="d3_proactive", name="Proactive Preventer", style="Early intervention",
           description="Acts on borderline values, shorter retest intervals, prevention first.", color="#DC2626"),
    Doctor(doctor_id="d4_conservative", name="Conservative Minimalist", style="Avoids over-testing",
           description="Watchful waiting, confirms before acting, longer intervals, avoids overdiagnosis.",
           color="#059669"),
    Doctor(doctor_id="d5_patient_centered", name="Patient-Centered Coach", style="Shared decision-making",
           description="Lifestyle first, plain language, weighs patient burden and preferences.", color="#7C3AED"),
]
DOCTOR_BY_ID = {d.doctor_id: d for d in DOCTORS}


def doctor_prompt(doctor_id: str) -> str:
    return (settings.prompts_dir / "doctors" / f"{doctor_id}.md").read_text()
