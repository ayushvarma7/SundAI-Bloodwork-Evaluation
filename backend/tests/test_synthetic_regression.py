"""Regression test: the guideline rules on ALL synthetic trajectories (12 scenarios x 8 patients x 4 visits).

Three layers:
  1. clinical invariants per visit (independent of the rule table's exact wording)
  2. scenario paths: each patient's glycemic state across visits matches the scenario design
     in data/synthetic/generate_trajectories.py
  3. golden snapshot: the exact rule set fired at every visit (tests/golden/synthetic_rules.json)

When a rule change is intended, refresh the snapshot and review the diff in git:
    UPDATE_GOLDEN=1 uv run pytest tests/test_synthetic_regression.py
"""
import asyncio
import importlib.util
import json
import os
from collections import defaultdict

import pytest

from app.cases.ingest import ingest_any
from app.guideline.engine import plan as guideline_plan
from app.rag.rules_plan import case_to_panel

from .conftest import REPO

SYN = REPO / "data" / "synthetic"
GOLDEN = REPO / "backend" / "tests" / "golden" / "synthetic_rules.json"
RANGE_RULES = {"DM_RANGE_BOTH", "DM_RANGE_A1C", "DM_RANGE_FPG"}
SCREENING_RULES = RANGE_RULES | {"DM_DISCORDANT", "PRE_A1C", "PRE_FPG", "PRE_METFORMIN", "NORMAL_RESCREEN",
                                 "SCREEN_ORDER", "METSYN"}
KNOWN_DM_RULES = {"DM_A1C_ABOVE_GOAL", "DM_A1C_INDIVIDUALIZE", "DM_A1C_AT_GOAL", "DM_OVERTREATMENT",
                  "DM_A1C_MISSING", "DM_KIDNEY_ANNUAL", "DM_UACR", "DM_EGFR", "DM_EGFR_SEVERE", "DM_STATIN_START",
                  "DM_STATIN_ASCVD", "DM_STATIN_INTENSIFY", "DM_LIPID_ANNUAL", "DM_BP"}


def _generator():
    spec = importlib.util.spec_from_file_location("gen", SYN / "generate_trajectories.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def visits():
    """[{record, case, fired}] for every synthetic visit, through the same path as the app."""
    records = json.loads((SYN / "patients.json").read_text())["cases"]
    cases, _ = asyncio.run(ingest_any(records, save=False, replace_existing=True))
    assert len(cases) == len(records) == 384
    out = []
    for rec, case in zip(records, cases):
        fired = {f["rule_id"] for f in guideline_plan(case_to_panel(case))["findings"]}
        labs = {l.name: l.value for l in case.labs}
        out.append({"rec": rec, "case": case, "labs": labs, "fired": fired})
    return out


def test_covers_all_scenarios(visits):
    by_scenario = defaultdict(set)
    for v in visits:
        by_scenario[v["rec"]["scenario"]].add(v["rec"]["series_id"])
    assert len(by_scenario) == 12
    assert all(len(p) == 8 for p in by_scenario.values())


def test_clinical_invariants(visits):
    errors = []
    for v in visits:
        r, f, labs = v["rec"], v["fired"], v["labs"]
        a1c, dx, age = labs["hba1c"], r["patient"]["has_diabetes"], r["patient"]["age"]
        where = f"{r['case_id']} (phase={r['phase']}, A1c={a1c}, dx={dx}, rules={sorted(f)})"
        if dx and f & SCREENING_RULES:
            errors.append(f"screening rule on a known diabetic: {where}")
        if not dx and f & KNOWN_DM_RULES:
            errors.append(f"known-diabetes rule on a screening patient: {where}")
        if a1c > 10 and "GLY_SAFETY" not in f:
            errors.append(f"A1c > 10 without GLY_SAFETY: {where}")
        if not dx and 5.7 <= a1c < 6.5 and not f & {"PRE_A1C", "DM_DISCORDANT"}:
            errors.append(f"prediabetes-range A1c without PRE_A1C/DM_DISCORDANT: {where}")
        if not dx and a1c >= 6.5 and not f & (RANGE_RULES | {"DM_DISCORDANT"}):
            errors.append(f"undiagnosed diabetes-range A1c without a confirm/range rule: {where}")
        if not dx and a1c < 5.7 and f & ({"PRE_A1C"} | RANGE_RULES):
            errors.append(f"normal A1c fired a prediabetes/diabetes-range rule: {where}")
        if dx:
            if (age < 65 and a1c >= 7) or (age >= 65 and a1c >= 8):
                if "DM_A1C_ABOVE_GOAL" not in f:
                    errors.append(f"above goal without DM_A1C_ABOVE_GOAL: {where}")
            elif age >= 65 and 7 <= a1c < 8:
                if "DM_A1C_INDIVIDUALIZE" not in f:
                    errors.append(f"age >= 65, A1c 7-7.9 without DM_A1C_INDIVIDUALIZE: {where}")
            elif not f & {"DM_A1C_AT_GOAL", "DM_OVERTREATMENT"}:
                errors.append(f"at goal without DM_A1C_AT_GOAL/DM_OVERTREATMENT: {where}")
            if r["phase"] == "diabetes_possible_overtreatment" and "DM_OVERTREATMENT" not in f:
                errors.append(f"overtreated older adult not flagged: {where}")
            if labs.get("uacr", 0) >= 30 and "DM_UACR" not in f:
                errors.append(f"UACR >= 30 in diabetes without DM_UACR: {where}")
            egfr = labs.get("egfr")
            if egfr is not None and 30 <= egfr < 60 and "DM_EGFR" not in f:
                errors.append(f"eGFR 30-59 in diabetes without DM_EGFR: {where}")
        if labs.get("ldl_c", 0) >= 190 and "LDL_SEVERE" not in f:
            errors.append(f"LDL >= 190 without LDL_SEVERE: {where}")
    assert not errors, f"{len(errors)} invariant violation(s):\n" + "\n".join(errors[:25])


def _state_from_rules(fired: set[str], a1c: float, dx: bool) -> str:
    if dx:
        return "known_dm"
    if fired & RANGE_RULES or ("DM_DISCORDANT" in fired and a1c >= 6.5):
        return "dm_range"
    if "PRE_A1C" in fired or ("DM_DISCORDANT" in fired and 5.7 <= a1c < 6.5):
        return "pre"
    return "normal"


def _state_from_design(target_a1c: float, dx: int) -> str:
    if dx:
        return "known_dm"
    return "normal" if target_a1c < 5.7 else "pre" if target_a1c < 6.5 else "dm_range"


def test_scenario_paths_match_design(visits):
    design = {s["id"]: s for s in _generator().SCENARIOS}
    series = defaultdict(list)
    for v in visits:
        series[v["rec"]["series_id"]].append(v)
    errors = []
    for sid, vs in series.items():
        vs.sort(key=lambda v: v["rec"]["visit"])
        sc = design[vs[0]["rec"]["scenario"]]
        expected = [_state_from_design(a, d) for a, d in zip(sc["a1c"], sc["dx"])]
        got = [_state_from_rules(v["fired"], v["labs"]["hba1c"], v["rec"]["patient"]["has_diabetes"]) for v in vs]
        if got != expected:
            errors.append(f"{sid}: expected {' → '.join(expected)}, got {' → '.join(got)}")
    assert not errors, f"{len(errors)}/96 patients off their scenario path:\n" + "\n".join(errors)


def test_golden_snapshot(visits):
    current = {v["rec"]["case_id"]: sorted(v["fired"]) for v in visits}
    if os.getenv("UPDATE_GOLDEN") == "1" or not GOLDEN.exists():
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(json.dumps(current, indent=1, sort_keys=True) + "\n")
        pytest.skip("golden snapshot written; commit tests/golden/synthetic_rules.json")
    golden = json.loads(GOLDEN.read_text())
    diffs = []
    for cid in sorted(set(golden) | set(current)):
        old, new = set(golden.get(cid, [])), set(current.get(cid, []))
        if old != new:
            diffs.append(f"{cid}: +{sorted(new - old)} -{sorted(old - new)}")
    assert not diffs, (f"{len(diffs)} visit(s) changed vs the golden snapshot (if intended: UPDATE_GOLDEN=1):\n"
                       + "\n".join(diffs[:30]))
