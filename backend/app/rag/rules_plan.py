"""Deterministic analysis: guideline rule engine (app/guideline, rules/rule_table.csv) -> contract Plan.

PatientCase --case_to_panel--> guideline panel --engine.plan--> fired rules + merged actions
            --to_contract--> Plan (ActionType/Target vocab) + evidence quotes from the papers
            linked to each rule (backend/corpus/manifest.json rule_ids). No LLM involved.
"""
from __future__ import annotations

import re
from datetime import date

from .. import storage
from ..config import settings
from ..corpus.index import INDEX, tokenize
from ..guideline.engine import plan as guideline_plan
from ..guideline.rules import load_rules
from ..models import Action, Analysis, Chunk, Citation, Finding, PatientCase, Plan, Usage, now
from .validate import validate_plan

STATINS = ("statin",)                       # atorvastatin, rosuvastatin, simvastatin, ...
SULFONYLUREAS = ("glipizide", "glyburide", "glimepiride", "gliclazide")
PANEL_LABS = ("hba1c", "fasting_glucose", "ldl_c", "hdl_c", "triglycerides", "total_cholesterol", "uacr",
              "creatinine", "fasting_insulin", "random_glucose", "ast", "alt", "platelets", "hemoglobin")
ENV_TO_LAB = {"hba1c": "hba1c", "fpg": "fasting_glucose", "rpg": "random_glucose", "ldl": "ldl_c", "hdl": "hdl_c",
              "tg": "triglycerides", "tc": "total_cholesterol", "uacr": "uacr", "egfr": "egfr",
              "creatinine": "creatinine", "ast": "ast", "alt": "alt", "platelets": "platelets",
              "hemoglobin": "hemoglobin"}

# guideline action vocabulary (rules/action_vocab.csv) -> contract ActionType / Target
ACTION_MAP = {
    "urgent_contact": ("URGENT_CARE", "primary_care_visit"),
    "diagnostic_visit": ("REFERRAL", "primary_care_visit"),
    "repeat_test": ("REPEAT_TEST", None),
    "order_test": ("ORDER_TEST", None),
    "routine_retest": ("MONITOR", None),
    "rescreen": ("MONITOR", "hba1c"),
    "lifestyle_program": ("LIFESTYLE", "diabetes_prevention_program"),
    "metformin_prevention": ("MEDICATION_REVIEW", "glucose_lowering_medication"),
    "treatment_adjustment": ("MEDICATION_REVIEW", "glucose_lowering_medication"),
    "ask_a1c_goal": ("MONITOR", "hba1c"),
    "kidney_protection": ("MEDICATION_REVIEW", "bp_medication"),
    "kidney_evaluation": ("REPEAT_TEST", "egfr_creatinine"),
    "statin_start": ("MEDICATION_REVIEW", "statin"),
    "statin_intensify": ("MEDICATION_REVIEW", "statin"),
    "bp_management": ("MONITOR", "blood_pressure"),
    "tg_evaluation": ("REPEAT_TEST", "lipid_panel"),
    "liver_evaluation": ("ORDER_TEST", "other"),
    "other": ("ORDER_TEST", "other"),
}
TEST_TO_TARGET = {"hba1c": "hba1c", "fasting_glucose": "fasting_glucose", "uacr": "uacr",
                  "egfr": "egfr_creatinine", "kidney_panel": "uacr", "lipid_panel": "lipid_panel",
                  "blood_pressure": "blood_pressure", "triglycerides": "lipid_panel"}
RULE_OVERRIDES = {"DM_EGFR_SEVERE": ("REFERRAL", "nephrology")}
NORMAL_RULES = {"DM_A1C_AT_GOAL", "NORMAL_RESCREEN"}
# Count-based rules reference every input whether or not it met its criterion; don't attribute them to labs
COMPOSITE_RULES = {"METSYN"}
BORDERLINE_PREFIX = ("PRE_", "METSYN")


def _has(meds: list[str], names: tuple[str, ...]) -> bool:
    return any(n in m.lower() for m in meds for n in names)


def case_to_panel(case: PatientCase) -> dict:
    p = case.patient
    meds = p.medications or []
    labs = {l.name: l.value for l in case.labs if l.name in PANEL_LABS}
    return {
        "patient_id": case.case_id,
        "panel_date": (case.panel_date or date.today()).isoformat(),
        "age": int(round(p.age)) if p.age is not None else None,
        "sex": p.sex if p.sex in ("M", "F") else None,
        "race_eth": p.race_ethnicity,
        "bmi": p.bmi,
        "waist_cm": p.waist_cm,
        "sbp": [p.sbp] if p.sbp is not None else [],
        "dbp": [p.dbp] if p.dbp is not None else [],
        "has_diabetes": bool(p.has_diabetes),
        "on_statin": _has(meds, STATINS),
        "on_insulin": _has(meds, ("insulin",)),
        "on_sulfonylurea": _has(meds, SULFONYLUREAS),
        "smoker": p.smoker == "current",
        "labs": labs,
    }


def _action_type_target(rule) -> tuple[str, str, str | None]:
    if rule.rule_id in RULE_OVERRIDES:
        a, t = RULE_OVERRIDES[rule.rule_id]
        return a, t, None
    kind = rule.action_types[0] if rule.action_types else "other"
    action_type, target = ACTION_MAP.get(kind, ("ORDER_TEST", "other"))
    if target is None:
        test = next((t for t in rule.tests if t != "*"), None)
        target = TEST_TO_TARGET.get(test or "", "other")
    detail = None if target != "other" else kind.replace("_", " ")
    return action_type, target, detail


# ---------- evidence: one verbatim quote per rule from its linked papers ----------

def _rule_docs() -> dict[str, set[str]]:
    links = storage.read_json(storage.path("corpus", "rule_links.json")) or {}
    out: dict[str, set[str]] = {}
    for doc_id, rule_ids in links.items():
        for r in rule_ids:
            out.setdefault(r, set()).add(doc_id)
    return out


def _best_sentence(text: str, query_tokens: set[str]) -> str:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.split()) >= 8]
    if not sentences:
        return " ".join(text.split()[:30])
    best = max(sentences, key=lambda s: len(set(tokenize(s)) & query_tokens))
    return " ".join(best.split()[:40])


def evidence_for_rule(rule, rule_docs: dict[str, set[str]]) -> tuple[Citation, Chunk] | None:
    if not INDEX.ready:
        return None
    query = f"{rule.action_text_doctor} {' '.join(t for t in rule.tests if t != '*')}"
    docs = rule_docs.get(rule.rule_id)
    hits = INDEX.search(query, 1, doc_ids=docs) if docs else []
    hits = hits or INDEX.search(query, 1)               # fall back to the whole library
    if not hits:
        return None
    chunk = hits[0].chunk
    quote = _best_sentence(chunk.text, set(tokenize(query)))
    return Citation(chunk_id=chunk.chunk_id, quote=quote), chunk


# ---------- engine output -> contract Plan ----------

def rules_plan(case: PatientCase) -> tuple[Plan, list[Chunk], dict]:
    out = guideline_plan(case_to_panel(case))
    rules = {r.rule_id: r for r in load_rules()}
    rule_docs = _rule_docs()
    evidence: dict[str, tuple[Citation, Chunk] | None] = {}

    def cite(rule_id: str) -> list[Citation]:
        if rule_id not in evidence:
            evidence[rule_id] = evidence_for_rule(rules[rule_id], rule_docs)
        ev = evidence[rule_id]
        return [ev[0].model_copy()] if ev else []

    actions = []
    for a in out["actions"]:
        primary = rules[a["rule_ids"][0]]
        action_type, target, detail = _action_type_target(primary)
        sources = "; ".join(f"{c['source']} {c['section']}".strip() for c in a["citations"])
        actions.append(Action(
            rank=a["rank"], action_type=action_type, target=target, target_detail=detail,
            description=a["action"], priority=a["priority"], timeframe_days=a["retest_days"],
            due_date=date.fromisoformat(a["due_date"]),
            rationale=f"Rule {', '.join(a['rule_ids'])} ({sources})"
                      + (" · interval/threshold is team judgment" if a["team_judgment"] else ""),
            citations=cite(primary.rule_id),
        ))

    fired = {f["rule_id"]: f for f in out["findings"]}
    findings = []
    for lab in case.labs:
        involved = [rid for rid, f in fired.items() if rid not in COMPOSITE_RULES
                    and any(ENV_TO_LAB.get(n) == lab.name for n in f["values"])]
        if not involved:
            continue
        if any(rules[r].priority == "urgent" for r in involved):
            status = "critical"
        elif all(r in NORMAL_RULES for r in involved):
            status = "normal"
        elif all(r.startswith(BORDERLINE_PREFIX) or r in NORMAL_RULES for r in involved):
            status = "borderline"
        else:
            status = "abnormal"
        findings.append(Finding(
            biomarker=lab.name, value=lab.value, unit=lab.unit, status=status,
            interpretation="Triggers " + ", ".join(involved), citations=cite(involved[0]),
        ))

    pathway = "known diabetes (monitoring)" if out["pathway"] == "B" else "no known diabetes (screening)"
    top = [a for a in out["actions"]][:3]
    plan = Plan(
        summary=(f"Pathway: {pathway}. {len(fired)} guideline rule(s) fired: {', '.join(fired) or 'none'}. "
                 f"{len(actions)} action(s) after merging."),
        findings=findings,
        actions=actions,
        patient_message=" ".join(a["patient_text"] for a in top)
                        or "Your results did not trigger any follow-up rule. Keep your routine check-ups.",
        uncertainty_notes="; ".join(out["warnings"]) or "Single time-point result; rules applied as written.",
    )
    chunks = list({ev[1].chunk_id: ev[1] for ev in evidence.values() if ev}.values())
    return plan, chunks, out


def analyze_case_rules(case: PatientCase) -> Analysis:
    plan, chunks, _ = rules_plan(case)
    validation = validate_plan(plan, {c.chunk_id: c for c in chunks})
    analysis = Analysis(
        analysis_id=storage.new_id("an"), case_id=case.case_id, created_at=now(),
        model=f"rules:{len(load_rules())}", plan=plan, evidence=chunks, validation=validation,
        usage=Usage(), disclaimer=settings.disclaimer,
    )
    storage.write_json(storage.path("analyses", case.case_id, f"{analysis.analysis_id}.json"), analysis)
    return analysis
