"""Deterministic fake LLM outputs. Used when MOCK_LLM=true or no API key is set.

Outputs are schema-valid and their citations pass validation, so the whole
pipeline (analysis, doctors, judge, consensus, metrics) runs for free.
"""
import json
import re

from .llm_schemas import (LLMAction, LLMCitation, LLMFinding, LLMJudgeItem, LLMJudgeOutput,
                          LLMPlan, MappedCase)

CHUNK_RE = re.compile(r'<chunk id="([^"]+)"[^>]*>\n(.*?)\n</chunk>', re.S)
CASE_RE = re.compile(r"<patient_case>\n(.*?)\n</patient_case>", re.S)


def _chunks(context: str) -> list[tuple[str, str]]:
    return [(cid, " ".join(text.split()[:12])) for cid, text in CHUNK_RE.findall(context)]


def _case(context: str) -> dict:
    m = CASE_RE.search(context)
    return json.loads(m.group(1)) if m else {}


def _rules(labs: dict[str, float], dm: bool) -> list[tuple[str, str, str, int | None, set[str]]]:
    """(action_type, target, priority, days, triggering labs)"""
    out = []
    a1c = labs.get("hba1c")
    if a1c is not None and a1c >= 6.5 and not dm:
        out.append(("REPEAT_TEST", "hba1c", "high", 14, {"hba1c"}))
    if a1c is not None and 5.7 <= a1c < 6.5 and not dm:
        out.append(("LIFESTYLE", "diabetes_prevention_program", "moderate", 30, {"hba1c"}))
        out.append(("MONITOR", "hba1c", "routine", 365, {"hba1c"}))
    if a1c is not None and a1c >= 7 and dm:
        out.append(("MEDICATION_REVIEW", "glucose_lowering_medication", "high", 90, {"hba1c"}))
    if labs.get("uacr", 0) >= 30:
        out.append(("REPEAT_TEST", "uacr", "high", 90, {"uacr"}))
    if labs.get("triglycerides", 0) >= 150:
        out.append(("LIFESTYLE", "diet", "moderate", 90, {"triglycerides"}))
    out.append(("MONITOR", "egfr_creatinine", "routine", 365, set()))
    return out


def _plan(context: str, instruction: str) -> LLMPlan:
    chunks = _chunks(context) or [("none", "")]
    case = _case(context)
    labs = {l["name"]: l["value"] for l in case.get("labs", [])}
    dm = bool((case.get("patient") or {}).get("has_diabetes"))
    rules = _rules(labs, dm)

    if "ROLE: Busy primary care" in instruction:
        rules = rules[:3]
    elif "ROLE: Conservative minimalist" in instruction:
        rules = [(a, t, p, d * 2 if d else d, trig) for a, t, p, d, trig in rules[:2]]
    elif "ROLE: Proactive" in instruction:
        rules = [(a, t, p, max(7, d // 2) if d else d, trig) for a, t, p, d, trig in rules]
    elif "ROLE: Patient-centered" in instruction:
        rules = sorted(rules, key=lambda r: r[0] != "LIFESTYLE")

    def cite(i: int) -> list[LLMCitation]:
        cid, quote = chunks[i % len(chunks)]
        return [LLMCitation(chunk_id=cid, quote=quote)] if cid != "none" else []

    actions = [
        LLMAction(action_type=a, target=t, target_detail=None,
                  description=f"Mock: {a.replace('_', ' ').lower()} for {t.replace('_', ' ')}.",
                  priority=p, timeframe_days=d, rationale="Mock rationale.", citations=cite(i))
        for i, (a, t, p, d, _) in enumerate(rules)
    ]
    triggered = set().union(*(r[4] for r in rules)) if rules else set()
    findings = [
        LLMFinding(biomarker=name, value=value, unit=None,
                   status="abnormal" if name in triggered else "normal",
                   interpretation="Mock interpretation.", citations=cite(i))
        for i, (name, value) in enumerate(labs.items())
    ]
    return LLMPlan(summary="Mock plan generated without calling the model.", findings=findings,
                   actions=actions,
                   patient_message="This is a mock plan for testing. Please discuss your results with your clinician.",
                   uncertainty_notes="Mock mode: no model was called.")


def _judge(instruction: str) -> LLMJudgeOutput:
    blocks = re.split(r"### Plan ([A-Z])\n", instruction)[1:]
    scores = []
    for label, body in zip(blocks[0::2], blocks[1::2]):
        n_actions = body.count('"action_type"')
        s = 3 + n_actions % 3
        scores.append(LLMJudgeItem(plan_label=label, evidence_support=s, completeness=s, safety=s,
                                   actionability=s, clarity=s, overall=s, comment="mock"))
    return LLMJudgeOutput(scores=scores)


def mock_response(schema, context: str, instruction: str):
    if schema is LLMPlan:
        return _plan(context, instruction)
    if schema is LLMJudgeOutput:
        return _judge(instruction)
    if schema is MappedCase:
        return MappedCase(age=None, sex="unknown", bmi=None, sbp=None, dbp=None, smoker="unknown",
                          has_diabetes=None, medications=[], labs=[], unmapped_keys=[])
    raise ValueError(f"no mock for {schema.__name__}")
