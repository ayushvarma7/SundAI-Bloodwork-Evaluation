"""Rule engine + planner. Deterministic: same panel -> same plan."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from .normalizer import normalize
from .rules import PRIORITIES, Rule, load_rules, load_screening_criteria
from .safe_expr import EvalTrace, evaluate

DISCLAIMER = (
    "Decision support, not a diagnosis. These suggestions flag results that cross published guideline "
    "thresholds; a single lab result is never a diagnosis. Discuss every item with a clinician."
)
_GRADE_ORDER = {"A": 0, "B": 1, "C": 2, "E": 3}


def evaluate_rules(env: dict[str, Any]) -> list[tuple[Rule, dict]]:
    """Return (rule, finding) for every rule that fires on this env."""
    fired = []
    for rule in load_rules():
        if rule.pathway not in ("any", env["pathway"]):
            continue
        tr = EvalTrace()
        if not evaluate(rule.trigger_expr, env, tr):
            continue
        exceed = max((abs(v - t) / abs(t) for _, v, t in tr.crossings if t), default=0.0)
        fired.append((rule, {
            "rule_id": rule.rule_id,
            "trigger": rule.trigger_expr,
            "values": {n: env[n] for n in sorted(tr.names)},
            "priority": rule.priority,
            "exceedance": round(exceed, 4),
            "tree_agrees": None,
        }))
    return fired


def _sort_key(rule: Rule, exceed: float) -> tuple:
    return (
        PRIORITIES.index(rule.priority),
        _GRADE_ORDER.get((rule.evidence_grade or "").upper(), 9),
        -exceed,
        rule.rule_id,
    )


def plan(panel: dict[str, Any]) -> dict[str, Any]:
    env, warnings = normalize(panel)
    panel_date = date.fromisoformat(panel["panel_date"])
    fired = evaluate_rules(env)
    fired.sort(key=lambda rf: _sort_key(rf[0], rf[1]["exceedance"]))

    # merge actions sharing a merge key; primary = best-ranked rule in the group
    groups: dict[tuple, list[tuple[Rule, dict]]] = {}
    for rule, f in fired:
        groups.setdefault(rule.merge_key, []).append((rule, f))

    actions = []
    for members in groups.values():
        primary, pf = members[0]
        retest = min(r.retest_days for r, _ in members)
        citations, seen = [], set()
        for r, _ in members:
            for c in r.citations():
                k = (c["source"], c["section"])
                if k not in seen:
                    seen.add(k)
                    citations.append(c)
        actions.append({
            "_key": _sort_key(primary, pf["exceedance"]),
            "priority": primary.priority,
            "action": primary.action_text_doctor,
            "patient_text": primary.action_text_patient,
            "retest_days": retest,
            "due_date": (panel_date + timedelta(days=retest)).isoformat(),
            "rule_ids": [r.rule_id for r, _ in members],
            "team_judgment": any(r.team_judgment for r, _ in members),
            "citations": citations,
        })
    actions.sort(key=lambda a: a.pop("_key"))
    for i, a in enumerate(actions, 1):
        a["rank"] = i

    derived = {k: env[k] for k in (
        "hba1c", "fpg", "ldl", "hdl", "tg", "tc", "uacr", "creatinine", "egfr", "sbp", "dbp",
        "rpg", "ast", "alt", "platelets", "hemoglobin", "fib4", "anemia",
        "prediabetes", "glycemia_normal", "risk_factor", "cv_risk_factor")}
    return {
        "patient_id": panel.get("patient_id"),
        "panel_date": panel["panel_date"],
        "pathway": env["pathway"],
        "derived": derived,
        "warnings": warnings,
        "findings": [f for _, f in fired],
        "actions": actions,
        "disclaimer": DISCLAIMER,
    }


def compare_screening(panel: dict[str, Any]) -> dict[str, Any]:
    """ADA vs USPSTF: would each guideline have screened this person, and what do the labs show?"""
    env, _ = normalize(panel)
    verdicts = []
    for c in load_screening_criteria():
        verdicts.append({
            "criteria_id": c["criteria_id"], "label": c["label"], "expr": c["expr"],
            "source": c["source"], "section": c["section"],
            "would_screen": bool(evaluate(c["expr"], env)),
        })
    a1c, fpg = env["hba1c"], env["fpg"]
    dysglycemia = (a1c is not None and a1c >= 5.7) or (fpg is not None and fpg >= 100)
    lab_status = (
        "diabetes_range" if (a1c is not None and a1c >= 6.5) or (fpg is not None and fpg >= 126)
        else "prediabetes_range" if dysglycemia
        else "normal" if (a1c is not None or fpg is not None) else "no_glycemic_labs"
    )
    for v in verdicts:
        v["missed_dysglycemia"] = dysglycemia and not v["would_screen"]
    ws = [v["would_screen"] for v in verdicts]
    return {
        "patient_id": panel.get("patient_id"),
        "has_diabetes": env["has_diabetes"],
        "lab_status": lab_status,
        "verdicts": verdicts,
        "guidelines_disagree": len(set(ws)) > 1,
        "disclaimer": DISCLAIMER,
    }
