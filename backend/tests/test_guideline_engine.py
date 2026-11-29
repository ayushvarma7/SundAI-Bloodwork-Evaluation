import copy
import re

import pytest
from fastapi.testclient import TestClient

from app.guideline.engine import plan
from app.guideline.api import app, demo_patients
from app.guideline.normalizer import ckd_epi_2021, normalize
from app.guideline.rules import load_rules
from app.guideline.safe_expr import ExprError, evaluate

client = TestClient(app)
PTS = demo_patients()


def base(**kw):
    p = {"panel_date": "2026-11-29", "age": 50, "sex": "M", "has_diabetes": False, "labs": {}}
    labs = kw.pop("labs", {})
    p.update(kw)
    p["labs"].update(labs)
    return p


def rule_ids(p):
    return {f["rule_id"] for f in plan(p)["findings"]}


# ---------- demo patients (README §13) ----------

def test_patient_a_two_tests_above_threshold():
    r = plan(PTS["patient_a"])
    assert r["pathway"] == "A"
    top = r["actions"][0]
    assert top["rule_ids"] == ["DM_RANGE_BOTH"] and top["priority"] == "high"
    assert top["due_date"] == "2026-12-13"
    assert "DM_RANGE_A1C" not in rule_ids(PTS["patient_a"])


def test_patient_b_prediabetes_and_guidelines_disagree():
    assert rule_ids(PTS["patient_b"]) == {"PRE_A1C"}
    r = client.get("/compare/patient_b").json()
    v = {x["criteria_id"]: x for x in r["verdicts"]}
    assert v["ADA"]["would_screen"] is True
    assert v["USPSTF"]["would_screen"] is False and v["USPSTF"]["missed_dysglycemia"] is True
    assert r["guidelines_disagree"] and r["lab_status"] == "prediabetes_range"


def test_patient_c_known_diabetes():
    r = plan(PTS["patient_c"])
    assert r["pathway"] == "B"
    ids = {f["rule_id"] for f in r["findings"]}
    assert {"DM_A1C_ABOVE_GOAL", "DM_UACR", "DM_BP"} <= ids
    assert "DM_KIDNEY_ANNUAL" not in ids and "DM_STATIN_START" not in ids
    by = {a["rule_ids"][0]: a for a in r["actions"]}
    assert by["DM_A1C_ABOVE_GOAL"]["retest_days"] == 90
    assert by["DM_UACR"]["retest_days"] == 90
    assert [a["priority"] for a in r["actions"]] == ["high", "high", "moderate"]


# ---------- edge cases ----------

def test_discordant_tests():
    assert rule_ids(base(labs={"hba1c": 6.8, "fasting_glucose": 110})) == {"DM_DISCORDANT"}
    assert rule_ids(base(labs={"hba1c": 6.0, "fasting_glucose": 130})) == {"DM_DISCORDANT"}


def test_single_test_confirm():
    assert rule_ids(base(labs={"hba1c": 6.6})) == {"DM_RANGE_A1C"}
    assert rule_ids(base(labs={"fasting_glucose": 127})) == {"DM_RANGE_FPG"}


def test_missing_uacr_in_known_diabetes():
    p = base(has_diabetes=True, on_statin=True, labs={"hba1c": 6.8, "creatinine": 1.0, "ldl_c": 60})
    r = plan(p)
    ids = {f["rule_id"] for f in r["findings"]}
    assert "DM_KIDNEY_ANNUAL" in ids
    a = next(a for a in r["actions"] if "DM_KIDNEY_ANNUAL" in a["rule_ids"])
    assert a["retest_days"] == 30 and a["due_date"] == "2026-12-29"


def test_missing_ldl_in_known_diabetes():
    p = base(has_diabetes=True, labs={"hba1c": 6.8, "uacr": 10, "creatinine": 1.0})
    assert "DM_LIPID_ANNUAL" in rule_ids(p)


def test_age_65_a1c_7_5_individualize_not_above_goal():
    p = base(age=70, has_diabetes=True, on_statin=True, labs={"hba1c": 7.5, "uacr": 10, "creatinine": 1.0, "ldl_c": 60})
    ids = rule_ids(p)
    assert "DM_A1C_INDIVIDUALIZE" in ids
    assert "DM_A1C_ABOVE_GOAL" not in ids and "DM_A1C_AT_GOAL" not in ids


def test_a1c_10_5_safety_first():
    r = plan(base(labs={"hba1c": 10.5}))
    assert r["actions"][0]["rule_ids"] == ["GLY_SAFETY"]
    assert r["actions"][0]["priority"] == "urgent" and r["actions"][0]["retest_days"] == 7
    assert "DM_RANGE_A1C" in {f["rule_id"] for f in r["findings"]}
    r = plan(base(has_diabetes=True, labs={"hba1c": 10.5}))
    assert r["actions"][0]["rule_ids"] == ["GLY_SAFETY"]


def test_prediabetes_both_tests_merge_into_one_action():
    r = plan(base(labs={"hba1c": 6.0, "fasting_glucose": 110}))
    lifestyle = [a for a in r["actions"] if "PRE_A1C" in a["rule_ids"]]
    assert len(lifestyle) == 1 and set(lifestyle[0]["rule_ids"]) == {"PRE_A1C", "PRE_FPG"}


def test_metformin_prevention():
    assert "PRE_METFORMIN" in rule_ids(base(age=45, bmi=36, labs={"hba1c": 6.1}))
    assert "PRE_METFORMIN" not in rule_ids(base(age=62, bmi=36, labs={"hba1c": 6.1}))


def test_normal_rescreen():
    assert rule_ids(base(age=40, labs={"hba1c": 5.2})) == {"NORMAL_RESCREEN"}
    assert rule_ids(base(age=28, bmi=22, labs={"hba1c": 5.2})) == set()
    assert rule_ids(base(age=28, bmi=24, race_eth="nh_asian", family_hx_diabetes=True, labs={"hba1c": 5.2})) == {"NORMAL_RESCREEN"}


def test_tg_severe_any_pathway():
    assert "TG_SEVERE" in rule_ids(base(labs={"triglycerides": 600}))


def test_unit_conversion():
    env, _ = normalize(base(labs={"hba1c": {"value": 53, "unit": "mmol/mol"}, "fasting_glucose": {"value": 7.0, "unit": "mmol/L"}}))
    assert env["hba1c"] == pytest.approx(7.0, abs=0.05)
    assert env["fpg"] == pytest.approx(126.1, abs=0.2)


def test_unit_plausibility_warning():
    _, w = normalize(base(labs={"hba1c": 53}))
    assert w and "hba1c" in w[0]


def test_bad_unit_is_422():
    r = client.post("/analyze", json=base(labs={"hba1c": {"value": 7, "unit": "bananas"}}))
    assert r.status_code == 422


def test_egfr_ckd_epi_2021():
    assert ckd_epi_2021(1.0, 50, "M") == pytest.approx(91.7, abs=0.5)
    assert ckd_epi_2021(1.0, 50, "F") == pytest.approx(68.5, abs=0.5)


# ---------- invariants ----------

def test_deterministic():
    p = PTS["patient_c"]
    assert plan(copy.deepcopy(p)) == plan(copy.deepcopy(p))


DIAG = re.compile(r"\byou have (diabetes|prediabetes)\b|\bdiagnosed with\b", re.I)
DRUGS = re.compile(r"\b(insulin|sulfonylurea|glp-?1|sglt2|semaglutide|atorvastatin|rosuvastatin|lisinopril|losartan|ace inhibitor|arb)\b|\bmg\b(?!/)", re.I)


def test_rule_table_language():
    for r in load_rules():
        for t in (r.action_text_doctor, r.action_text_patient):
            assert not DIAG.search(t), (r.rule_id, t)
            assert not DRUGS.search(t), (r.rule_id, t)
            if "metformin" in t.lower():
                assert r.rule_id == "PRE_METFORMIN"


def test_every_action_has_rule_and_citation():
    for p in PTS.values():
        r = plan(p)
        assert r["disclaimer"].startswith("Decision support, not a diagnosis")
        for a in r["actions"]:
            assert a["rule_ids"] and a["citations"]
            assert all(c["source"] and c["section"] for c in a["citations"])


def test_every_rule_has_vocab():
    for r in load_rules():
        assert r.action_types, r.rule_id


def test_safe_expr_rejects_code():
    for bad in ["__import__('os')", "hba1c.__class__", "[x for x in y]", "open('f')", "lambda: 1"]:
        with pytest.raises(ExprError):
            evaluate(bad, {"hba1c": 1, "y": []})


# ---------- API ----------

def test_api_endpoints():
    assert client.get("/health").json()["status"] == "ok"
    assert len(client.get("/rules").json()) == len(load_rules())
    assert client.get("/rules/DM_UACR").json()["section"] == "§11"
    assert client.get("/rules/NOPE").status_code == 404
    assert set(client.get("/patients/demo").json()) == {"patient_a", "patient_b", "patient_c"}
    r = client.post("/analyze", json=PTS["patient_a"])
    assert r.status_code == 200 and r.json()["actions"][0]["rule_ids"] == ["DM_RANGE_BOTH"]
    assert client.post("/analyze", json={"age": 50}).status_code == 422
    assert client.get("/compare/nobody").status_code == 404


def test_plan_matches_schema():
    import json
    from jsonschema import Draft202012Validator
    from app.guideline.api import SCHEMAS
    v = Draft202012Validator(json.loads((SCHEMAS / "plan.schema.json").read_text()))
    for p in PTS.values():
        v.validate(plan(p))


# ---------- rule review fixes (2026-11-29) ----------

def dm(**kw):
    labs = {"hba1c": 6.8, "uacr": 10, "creatinine": 1.0, "ldl_c": 60}
    labs.update(kw.pop("labs", {}))
    return base(has_diabetes=True, labs=labs, **kw)


def test_fix1_statin_ascvd_any_age():
    ids = rule_ids(dm(age=80, cvd_history=True, on_statin=False))
    assert "DM_STATIN_ASCVD" in ids and "DM_STATIN_START" not in ids
    a = next(a for a in plan(dm(age=80, cvd_history=True)) ["actions"] if "DM_STATIN_ASCVD" in a["rule_ids"])
    assert a["priority"] == "high"
    ids = rule_ids(dm(age=50, cvd_history=False, on_statin=False))
    assert "DM_STATIN_START" in ids and "DM_STATIN_ASCVD" not in ids


def test_fix2_ldl_goal_55_with_ascvd():
    assert "DM_STATIN_INTENSIFY" in rule_ids(dm(cvd_history=True, on_statin=True, labs={"ldl_c": 62}))
    assert "DM_STATIN_INTENSIFY" not in rule_ids(dm(cvd_history=True, on_statin=True, labs={"ldl_c": 50}))
    assert "DM_STATIN_INTENSIFY" not in rule_ids(dm(on_statin=True, labs={"ldl_c": 62}))


def test_fix3_egfr_below_30_nephrology():
    # creatinine 3.0, age 60, male -> eGFR ~23
    ids = rule_ids(dm(labs={"creatinine": 3.0}, age=60))
    assert "DM_EGFR_SEVERE" in ids and "DM_EGFR" not in ids
    ids = rule_ids(dm(labs={"creatinine": 1.5}, age=60))  # ~52
    assert "DM_EGFR" in ids and "DM_EGFR_SEVERE" not in ids


def test_fix4_screening_test_needed():
    assert "SCREEN_ORDER" in rule_ids(base(age=45, labs={"hdl_c": 50}))
    assert "SCREEN_ORDER" not in rule_ids(base(age=28, bmi=22, labs={}))
    assert "SCREEN_ORDER" not in rule_ids(base(age=45, labs={"hba1c": 5.2}))
    assert "SCREEN_ORDER" not in rule_ids(base(age=45, has_diabetes=True, labs={}))


def test_fix5_6_wording():
    from app.guideline.rules import get_rule
    assert "past 12 months" in get_rule("DM_KIDNEY_ANNUAL").action_text_doctor
    assert "past 12 months" in get_rule("DM_LIPID_ANNUAL").action_text_doctor
    assert "repeat to confirm" in get_rule("DM_EGFR").action_text_doctor


# ---------- catalog review additions (2026-11-29) ----------

def test_fib4_computed():
    env, _ = normalize(base(age=60, labs={"ast": 40, "alt": 25, "platelets": 200}))
    assert env["fib4"] == pytest.approx(60 * 40 / (200 * 5), abs=0.01)  # 2.4
    env, _ = normalize(base(labs={"ast": 40}))
    assert env["fib4"] is None


def test_fib4_rules():
    liver = {"ast": 40, "alt": 25, "platelets": 200}  # age 60 -> 2.4
    ids = rule_ids(dm(age=60, labs=liver))
    assert "LIVER_FIB4_INDET" in ids and "LIVER_FIB4_HIGH" not in ids
    ids = rule_ids(dm(age=60, labs={"ast": 60, "alt": 25, "platelets": 150}))  # 4.8
    assert "LIVER_FIB4_HIGH" in ids
    assert "LIVER_FIB4_INDET" in rule_ids(base(age=60, labs={"hba1c": 6.0, **liver}))  # prediabetes
    assert not {"LIVER_FIB4_INDET", "LIVER_FIB4_HIGH"} & rule_ids(base(age=60, labs={"hba1c": 5.2, **liver}))  # normal glycemia
    assert not {"LIVER_FIB4_INDET", "LIVER_FIB4_HIGH"} & rule_ids(dm(age=30, labs=liver))  # under 35


def test_a1c_reliability_caveat():
    assert "A1C_RELIABILITY" in rule_ids(dm(sex="F", labs={"hemoglobin": 10.5}))
    assert "A1C_RELIABILITY" in rule_ids(dm(labs={"creatinine": 3.0}, age=60))  # eGFR < 30
    assert "A1C_RELIABILITY" not in rule_ids(dm(labs={"hemoglobin": 14.5}))


def test_random_glucose_safety():
    r = plan(base(labs={"random_glucose": 320}))
    assert r["actions"][0]["rule_ids"] == ["GLY_SAFETY"]
    assert "GLY_SAFETY" not in rule_ids(base(labs={"random_glucose": 180}))


def test_cystatin_wording():
    from app.guideline.rules import get_rule
    assert "cystatin C" in get_rule("DM_EGFR").action_text_doctor
    assert "cystatin C" in get_rule("DM_EGFR_SEVERE").action_text_doctor


# ---------- reported gaps (2026-11-29) ----------

def test_gap_controlled_diabetes_gets_6_month_retest():
    r = plan(dm(on_statin=True, labs={"hba1c": 6.6}))
    a = next(a for a in r["actions"] if "DM_A1C_AT_GOAL" in a["rule_ids"])
    assert a["retest_days"] == 180


def test_gap_overtreatment_flagged_not_at_goal():
    ids = rule_ids(dm(age=77, on_insulin=True, on_sulfonylurea=True, on_statin=True, labs={"hba1c": 5.6}))
    assert "DM_OVERTREATMENT" in ids and "DM_A1C_AT_GOAL" not in ids
    a = next(a for a in plan(dm(age=77, on_sulfonylurea=True, on_statin=True, labs={"hba1c": 5.6}))["actions"]
             if "DM_OVERTREATMENT" in a["rule_ids"])
    assert a["priority"] == "high"
    # no hypoglycemia-risk meds, or younger: plain at-goal
    assert "DM_OVERTREATMENT" not in rule_ids(dm(age=77, on_statin=True, labs={"hba1c": 5.6}))
    assert "DM_OVERTREATMENT" not in rule_ids(dm(age=55, on_insulin=True, on_statin=True, labs={"hba1c": 5.6}))


def test_gap_ldl_190_any_pathway():
    assert "LDL_SEVERE" in rule_ids(base(age=45, labs={"hba1c": 5.3, "ldl_c": 208}))
    assert "LDL_SEVERE" in rule_ids(dm(age=35, labs={"ldl_c": 208}))
    assert "LDL_SEVERE" not in rule_ids(base(age=45, labs={"hba1c": 5.3, "ldl_c": 150}))


def test_gap_fasting_glucose_alone():
    assert rule_ids(base(labs={"fasting_glucose": 160})) == {"DM_RANGE_FPG"}
    ids = rule_ids(base(has_diabetes=True, on_statin=True, labs={"fasting_glucose": 160, "uacr": 10, "creatinine": 1.0, "ldl_c": 60}))
    assert "DM_A1C_MISSING" in ids
