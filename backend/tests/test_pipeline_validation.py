"""End-to-end pipeline validation on the synthetic trajectories (data/synthetic, 96 patients x 4 visits).

Path under test (the real app): POST /api/cases (ingest any JSON) -> PatientCase -> case_to_panel ->
guideline rule engine (rules/rule_table.csv) -> contract Plan via POST /api/cases/{id}/analyze.

Three layers:
1. Invariants on every one of the 384 analyses (structure, ordering, dates, language, determinism, no LLM).
2. An independent oracle: key ADA thresholds re-implemented here from the guideline text (own eGFR too) and
   checked against what the pipeline fired, visit by visit.
3. Scenario stories: each of the 12 trajectories follows its clinical path across visits.
"""
import json
import re
from datetime import date, timedelta

import pytest

from app.guideline.rules import load_rules

from .conftest import REPO

DATA = REPO / "data" / "synthetic" / "patients.json"
PRIORITY_ORDER = ["urgent", "high", "moderate", "routine"]
SCREENING_RULES = {"PRE_A1C", "PRE_FPG", "PRE_METFORMIN", "DM_RANGE_BOTH", "DM_RANGE_A1C", "DM_RANGE_FPG",
                   "DM_DISCORDANT", "NORMAL_RESCREEN", "SCREEN_ORDER", "METSYN"}
MONITORING_RULES = {r.rule_id for r in load_rules() if r.pathway == "B"}
GLYCEMIC_FLAGS = {"GLY_SAFETY", "PRE_A1C", "PRE_FPG", "DM_RANGE_BOTH", "DM_RANGE_A1C", "DM_RANGE_FPG", "DM_DISCORDANT"}
A1C_FLAGS = GLYCEMIC_FLAGS - {"PRE_FPG"}


def lab(rec, name):
    return next((l["value"] for l in rec["labs"] if l["name"] == name), None)


def fpg_prediabetes(rec) -> bool:
    """ADA: fasting glucose 100-125 is prediabetes on its own, even with a normal A1c."""
    f = lab(rec, "fasting_glucose")
    return f is not None and 100 <= f < 126
DIAGNOSIS_WORDS = re.compile(r"\byou have (diabetes|prediabetes)\b|\bdiagnosed with\b", re.I)
DRUG_WORDS = re.compile(r"\b(insulin|glipizide|glyburide|glimepiride|semaglutide|empagliflozin|sitagliptin|"
                        r"lisinopril|losartan|atorvastatin|rosuvastatin|simvastatin)\b|\b\d+\s?mg\b(?!/)", re.I)


# ---------------------------------------------------------------- fixtures

def load_cases() -> list[dict]:
    return json.loads(DATA.read_text())["cases"]


def fired(analysis: dict) -> set[str]:
    """All rule ids behind the plan (merged actions list several: 'Rule A, B (sources)')."""
    out = set()
    for a in analysis["plan"]["actions"]:
        m = re.match(r"Rule ([A-Z0-9_, ]+?) \(", a["rationale"])
        assert m, f"rationale without a rule id: {a['rationale']!r}"
        out |= {x.strip() for x in m.group(1).split(",")}
    return out


@pytest.fixture(scope="module")
def runs(client):
    """Ingest all 384 visits once, analyze each once. -> {case_id: (record, analysis)}"""
    cases = load_cases()
    r = client.post("/api/cases", json={"cases": cases})
    assert r.status_code == 201, r.text[:300]
    out = {}
    for c in cases:
        a = client.post(f"/api/cases/{c['case_id']}/analyze")
        assert a.status_code == 200, f"{c['case_id']}: {a.text[:200]}"
        out[c["case_id"]] = (c, a.json())
    return out


def series(runs, scenario: str) -> dict[str, list[tuple[dict, dict]]]:
    by = {}
    for rec, an in runs.values():
        if rec["scenario"] == scenario:
            by.setdefault(rec["series_id"], []).append((rec, an))
    return {k: sorted(v, key=lambda x: x[0]["visit"]) for k, v in by.items()}


# ---------------------------------------------------------------- 1. invariants on every analysis

def test_all_visits_ingest_and_analyze(runs):
    assert len(runs) == 384
    assert {rec["scenario"] for rec, _ in runs.values()} == {s for s in json.loads(
        (REPO / "data" / "synthetic" / "scenarios.json").read_text()) for s in [s["id"]]}


def test_every_plan_is_rule_based_and_offline(runs):
    n_rules = len(load_rules())
    for cid, (_, an) in runs.items():
        assert an["model"] == f"rules:{n_rules}", cid
        assert an["usage"]["calls"] == 0, f"{cid} called the LLM"


def test_every_action_is_traceable_ranked_and_dated(runs):
    known = {r.rule_id for r in load_rules()}
    for cid, (rec, an) in runs.items():
        acts = an["plan"]["actions"]
        assert [a["rank"] for a in acts] == list(range(1, len(acts) + 1)), cid
        prios = [PRIORITY_ORDER.index(a["priority"]) for a in acts]
        assert prios == sorted(prios), f"{cid}: actions not in priority order {prios}"
        panel = date.fromisoformat(rec["panel_date"])
        for a in acts:
            assert date.fromisoformat(a["due_date"]) == panel + timedelta(days=a["timeframe_days"]), cid
            assert a["timeframe_days"] >= 0
        assert fired(an) <= known, f"{cid}: unknown rule ids {fired(an) - known}"


def test_no_diagnosis_language_or_drug_names_in_actions(runs):
    for cid, (_, an) in runs.items():
        for a in an["plan"]["actions"]:
            assert not DIAGNOSIS_WORDS.search(a["description"]), (cid, a["description"])
            drugs = DRUG_WORDS.findall(a["description"])
            assert not drugs, (cid, drugs, a["description"])
        assert not DIAGNOSIS_WORDS.search(an["plan"]["patient_message"]), cid


def test_citations_resolve_to_library_chunks(runs):
    for cid, (_, an) in runs.items():
        chunk_ids = {c["chunk_id"] for c in an["evidence"]}
        for a in an["plan"]["actions"]:
            for c in a["citations"]:
                assert c["chunk_id"] in chunk_ids, (cid, c["chunk_id"])


def test_same_visit_same_plan(client, runs):
    """Determinism: re-analyzing gives an identical plan (2 visits per scenario)."""
    picked = {}
    for cid, (rec, _) in runs.items():
        picked.setdefault(rec["scenario"], [])
        if len(picked[rec["scenario"]]) < 2:
            picked[rec["scenario"]].append(cid)
    for ids in picked.values():
        for cid in ids:
            again = client.post(f"/api/cases/{cid}/analyze").json()
            assert again["plan"] == runs[cid][1]["plan"], cid


# ---------------------------------------------------------------- 2. independent oracle

def ckd_epi_2021(scr, age, sex):
    """Inker et al. NEJM 2021 (race-free), written independently of the backend."""
    k, a = (0.7, -0.241) if sex == "F" else (0.9, -0.302)
    e = 142 * min(scr / k, 1) ** a * max(scr / k, 1) ** -1.2 * 0.9938 ** age
    return e * (1.012 if sex == "F" else 1)


def oracle(rec) -> tuple[set[str], set[str]]:
    """(must fire, must not fire) from ADA 2026 thresholds applied to the raw visit."""
    labs = {l["name"]: l["value"] for l in rec["labs"]}
    p = rec["patient"]
    age = int(round(p["age"]))                     # the pipeline rounds age the same way
    meds = " ".join(p.get("medications", [])).lower()
    a1c, fpg, uacr, ldl = labs.get("hba1c"), labs.get("fasting_glucose"), labs.get("uacr"), labs.get("ldl_c")
    egfr = ckd_epi_2021(labs["creatinine"], age, p["sex"]) if "creatinine" in labs else None
    dx = p["has_diabetes"]
    must, never = set(), set()

    severe = (a1c is not None and a1c > 10) or (fpg is not None and fpg >= 300)
    (must if severe else never).add("GLY_SAFETY")
    if ldl is not None:
        (must if ldl >= 190 else never).add("LDL_SEVERE")

    if not dx:
        never |= MONITORING_RULES
        hi_a, hi_f = a1c is not None and a1c >= 6.5, fpg is not None and fpg >= 126
        if hi_a and hi_f:
            must.add("DM_RANGE_BOTH")
        elif a1c is not None and fpg is not None and hi_a != hi_f:
            must.add("DM_DISCORDANT")
        if a1c is not None and 5.7 <= a1c < 6.5 and not hi_f:
            must.add("PRE_A1C")
        if a1c is not None and a1c < 5.7:
            never.add("PRE_A1C")
        if fpg is not None and 100 <= fpg < 126 and not hi_a:
            must.add("PRE_FPG")
        if fpg is not None and fpg < 100:
            never.add("PRE_FPG")
    else:
        never |= SCREENING_RULES
        hypo_meds = "insulin" in meds or any(s in meds for s in ("glipizide", "glyburide", "glimepiride"))
        if a1c is not None:
            if age >= 65 and a1c < 6.5 and hypo_meds:
                must.add("DM_OVERTREATMENT"); never.add("DM_A1C_AT_GOAL")
            elif a1c < 7:
                must.add("DM_A1C_AT_GOAL")
            if (age < 65 and a1c >= 7) or (age >= 65 and a1c >= 8):
                must.add("DM_A1C_ABOVE_GOAL")
            else:
                never.add("DM_A1C_ABOVE_GOAL")
            if age >= 65 and 7 <= a1c < 8:
                must.add("DM_A1C_INDIVIDUALIZE")
        if uacr is not None:
            (must if uacr >= 30 else never).add("DM_UACR")
        if egfr is not None:
            if egfr < 30:
                must.add("DM_EGFR_SEVERE")
            elif egfr < 60:
                must.add("DM_EGFR")
            else:
                never |= {"DM_EGFR", "DM_EGFR_SEVERE"}
        on_statin = "statin" in meds
        if on_statin:
            never.add("DM_STATIN_START")
        elif 40 <= age <= 75:
            must.add("DM_STATIN_START")        # synthetic patients carry no CVD history
        if p.get("sbp") is not None and p.get("dbp") is not None:
            (must if p["sbp"] >= 130 or p["dbp"] >= 80 else never).add("DM_BP")
    return must, never


def test_oracle_agrees_on_every_visit(runs):
    problems = []
    for cid, (rec, an) in runs.items():
        must, never = oracle(rec)
        got = fired(an)
        if must - got or never & got:
            problems.append(f"{cid}: missing {sorted(must - got)}, unexpected {sorted(never & got)}")
    assert not problems, f"{len(problems)} of {len(runs)} visits disagree:\n" + "\n".join(problems[:15])


def test_safety_rule_is_always_ranked_first(runs):
    for cid, (_, an) in runs.items():
        if "GLY_SAFETY" in fired(an):
            first = an["plan"]["actions"][0]
            assert first["priority"] == "urgent" and "GLY_SAFETY" in first["rationale"], cid


# ---------------------------------------------------------------- 3. scenario stories across visits

def test_stable_normal_never_gets_an_a1c_flag(runs):
    """Normal A1c every visit: no A1c-driven flag; PRE_FPG exactly when fasting glucose is 100-125."""
    for sid, visits in series(runs, "stable_normal").items():
        for rec, an in visits:
            assert not fired(an) & A1C_FLAGS, (rec["case_id"], fired(an))
            assert ("PRE_FPG" in fired(an)) == fpg_prediabetes(rec), (rec["case_id"], lab(rec, "fasting_glucose"))


def test_stable_pre_flagged_every_visit(runs):
    for sid, visits in series(runs, "stable_pre").items():
        for rec, an in visits:
            assert fired(an) & {"PRE_A1C", "PRE_FPG", "DM_DISCORDANT"}, rec["case_id"]


def test_pre_to_normal_flag_clears(runs):
    for sid, visits in series(runs, "pre_to_normal").items():
        assert fired(visits[0][1]) & {"PRE_A1C", "PRE_FPG"}, sid
        rec, an = visits[-1]
        assert not fired(an) & {"PRE_A1C", "DM_RANGE_A1C", "DM_RANGE_BOTH"}, sid
        assert ("PRE_FPG" in fired(an)) == fpg_prediabetes(rec), (sid, lab(rec, "fasting_glucose"))


def test_kidney_progression_picked_up(runs):
    for sid, visits in series(runs, "dm_kidney_progression").items():
        uacr = [next(l["value"] for l in rec["labs"] if l["name"] == "uacr") for rec, _ in visits]
        flagged = ["DM_UACR" in fired(an) for _, an in visits]
        assert flagged == [u >= 30 for u in uacr], (sid, uacr, flagged)
        assert flagged[-1], sid                     # UACR ~260 at the last visit


def test_controlled_to_uncontrolled_escalates(runs):
    for sid, visits in series(runs, "controlled_to_uncontrolled").items():
        first, last = fired(visits[0][1]), fired(visits[-1][1])
        assert "DM_A1C_ABOVE_GOAL" not in first, sid
        assert last & {"DM_A1C_ABOVE_GOAL", "GLY_SAFETY"}, sid


def test_new_onset_severe_starts_urgent(runs):
    for sid, visits in series(runs, "new_onset_severe").items():
        rec, an = visits[0]
        assert "GLY_SAFETY" in fired(an), sid
        assert an["plan"]["actions"][0]["priority"] == "urgent", sid
        assert fired(an) & {"DM_RANGE_A1C", "DM_RANGE_BOTH", "DM_DISCORDANT"}, sid


def test_overtreated_elderly_caught_at_the_end(runs):
    for sid, visits in series(runs, "overtreated_elderly").items():
        assert "DM_OVERTREATMENT" not in fired(visits[0][1]), sid   # A1c ~7.4
        assert "DM_OVERTREATMENT" in fired(visits[-1][1]), sid      # A1c ~5.6 on insulin + SU
        assert "DM_A1C_AT_GOAL" not in fired(visits[-1][1]), sid


def test_undiagnosed_progression_reaches_confirmation(runs):
    for scen in ("normal_pre_dm", "pre_dm", "normal_dm_rapid"):
        for sid, visits in series(runs, scen).items():
            undiagnosed_dm = [an for rec, an in visits if rec["phase"] == "diabetes_range_undiagnosed"]
            assert undiagnosed_dm, sid
            for an in undiagnosed_dm:
                assert fired(an) & {"DM_RANGE_A1C", "DM_RANGE_BOTH", "DM_RANGE_FPG", "DM_DISCORDANT"}, sid


def test_phase_labels_match_plans(runs):
    """The generator's phase label and the plan agree (catches drift between data and rules)."""
    expect = {
        "prediabetes": {"PRE_A1C", "PRE_FPG", "DM_DISCORDANT"},
        "diabetes_range_undiagnosed": {"DM_RANGE_A1C", "DM_RANGE_BOTH", "DM_RANGE_FPG", "DM_DISCORDANT"},
        "diabetes_above_goal": {"DM_A1C_ABOVE_GOAL", "DM_A1C_INDIVIDUALIZE", "GLY_SAFETY"},
        "diabetes_severe": {"GLY_SAFETY", "DM_A1C_ABOVE_GOAL"},
        "diabetes_controlled": {"DM_A1C_AT_GOAL", "DM_A1C_INDIVIDUALIZE", "DM_OVERTREATMENT"},
        "diabetes_possible_overtreatment": {"DM_OVERTREATMENT"},
    }
    misses = []
    for cid, (rec, an) in runs.items():
        want = expect.get(rec["phase"])
        if want and not fired(an) & want:
            misses.append(f"{cid} ({rec['phase']}, A1c {lab(rec, 'hba1c')})")
        if rec["phase"] == "normal" and not rec["patient"]["has_diabetes"]:
            if fired(an) & A1C_FLAGS:
                misses.append(f"{cid} (normal) fired {sorted(fired(an) & A1C_FLAGS)}")
            if ("PRE_FPG" in fired(an)) != fpg_prediabetes(rec):
                misses.append(f"{cid} (normal) PRE_FPG mismatch at FPG {lab(rec, 'fasting_glucose')}")
    assert not misses, f"{len(misses)} visits:\n" + "\n".join(misses[:15])


def test_report_fpg_noise_in_normal_phase(runs):
    """Data note, not a rule check: how often the generator's A1c-only 'normal' label has prediabetes-range FPG."""
    normal = [rec for rec, _ in runs.values() if rec["phase"] == "normal"]
    noisy = [rec["case_id"] for rec in normal if fpg_prediabetes(rec)]
    assert len(noisy) < len(normal) / 4, f"{len(noisy)}/{len(normal)} 'normal' visits have FPG 100-125: {noisy}"


# ---------------------------------------------------------------- 4. threshold boundaries through the pipeline
# The synthetic data is realistic but sparse at some cut-offs (e.g. no visit with UACR 30-39), so a shifted
# threshold could slip through. These crafted visits sit just below / at each cut-off and go through the same
# ingest -> analyze path.

def creat_for_egfr(target, age, sex):
    """Creatinine giving a CKD-EPI 2021 eGFR just around `target` (bisection on the independent formula)."""
    lo, hi = 0.3, 10.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if ckd_epi_2021(mid, age, sex) > target else (lo, mid)
    return round(hi, 3)


def visit(cid, age=50, sex="M", dx=False, meds=(), sbp=120, dbp=75, **labs):
    return {"case_id": cid, "label": cid, "panel_date": "2026-11-29",
            "patient": {"age": age, "sex": sex, "has_diabetes": dx, "medications": list(meds), "sbp": sbp, "dbp": dbp},
            "labs": [{"name": k, "value": v, "unit": ""} for k, v in labs.items()]}


DM_LABS = {"uacr": 10, "ldl_c": 60}
BOUNDARIES = [
    # (case, rule, should fire)
    (visit("b-a1c-6_9", dx=True, meds=["atorvastatin"], hba1c=6.9, creatinine=1.0, **DM_LABS), "DM_A1C_ABOVE_GOAL", False),
    (visit("b-a1c-7_0", dx=True, meds=["atorvastatin"], hba1c=7.0, creatinine=1.0, **DM_LABS), "DM_A1C_ABOVE_GOAL", True),
    (visit("b-old-7_9", age=70, dx=True, meds=["atorvastatin"], hba1c=7.9, creatinine=1.0, **DM_LABS), "DM_A1C_ABOVE_GOAL", False),
    (visit("b-old-8_0", age=70, dx=True, meds=["atorvastatin"], hba1c=8.0, creatinine=1.0, **DM_LABS), "DM_A1C_ABOVE_GOAL", True),
    (visit("b-a1c-10_0", hba1c=10.0), "GLY_SAFETY", False),
    (visit("b-a1c-10_1", hba1c=10.1), "GLY_SAFETY", True),
    (visit("b-fpg-299", fasting_glucose=299), "GLY_SAFETY", False),
    (visit("b-fpg-300", fasting_glucose=300), "GLY_SAFETY", True),
    (visit("b-fpg-99", hba1c=5.2, fasting_glucose=99), "PRE_FPG", False),
    (visit("b-fpg-100", hba1c=5.2, fasting_glucose=100), "PRE_FPG", True),
    (visit("b-fpg-125", fasting_glucose=125), "DM_RANGE_FPG", False),
    (visit("b-fpg-126", fasting_glucose=126), "DM_RANGE_FPG", True),
    (visit("b-a1c-5_6", hba1c=5.6), "PRE_A1C", False),
    (visit("b-a1c-5_7", hba1c=5.7), "PRE_A1C", True),
    (visit("b-a1c-6_4", hba1c=6.4), "DM_RANGE_A1C", False),
    (visit("b-a1c-6_5", hba1c=6.5), "DM_RANGE_A1C", True),
    (visit("b-uacr-29", dx=True, meds=["atorvastatin"], hba1c=6.8, creatinine=1.0, uacr=29, ldl_c=60), "DM_UACR", False),
    (visit("b-uacr-30", dx=True, meds=["atorvastatin"], hba1c=6.8, creatinine=1.0, uacr=30, ldl_c=60), "DM_UACR", True),
    (visit("b-egfr-61", age=60, dx=True, meds=["atorvastatin"], hba1c=6.8, creatinine=creat_for_egfr(61, 60, "M"), **DM_LABS), "DM_EGFR", False),
    (visit("b-egfr-59", age=60, dx=True, meds=["atorvastatin"], hba1c=6.8, creatinine=creat_for_egfr(59, 60, "M"), **DM_LABS), "DM_EGFR", True),
    (visit("b-egfr-31", age=60, dx=True, meds=["atorvastatin"], hba1c=6.8, creatinine=creat_for_egfr(31, 60, "M"), **DM_LABS), "DM_EGFR_SEVERE", False),
    (visit("b-egfr-29", age=60, dx=True, meds=["atorvastatin"], hba1c=6.8, creatinine=creat_for_egfr(29, 60, "M"), **DM_LABS), "DM_EGFR_SEVERE", True),
    (visit("b-ldl-189", hba1c=5.2, ldl_c=189), "LDL_SEVERE", False),
    (visit("b-ldl-190", hba1c=5.2, ldl_c=190), "LDL_SEVERE", True),
    (visit("b-bp-129-79", dx=True, meds=["atorvastatin"], sbp=129, dbp=79, hba1c=6.8, creatinine=1.0, **DM_LABS), "DM_BP", False),
    (visit("b-bp-130-79", dx=True, meds=["atorvastatin"], sbp=130, dbp=79, hba1c=6.8, creatinine=1.0, **DM_LABS), "DM_BP", True),
    (visit("b-over-64", age=64, dx=True, meds=["atorvastatin", "insulin glargine"], hba1c=6.0, creatinine=1.0, **DM_LABS), "DM_OVERTREATMENT", False),
    (visit("b-over-65", age=65, dx=True, meds=["atorvastatin", "insulin glargine"], hba1c=6.0, creatinine=1.0, **DM_LABS), "DM_OVERTREATMENT", True),
    (visit("b-over-6_5", age=70, dx=True, meds=["atorvastatin", "glipizide"], hba1c=6.5, creatinine=1.0, **DM_LABS), "DM_OVERTREATMENT", False),
    (visit("b-over-6_4", age=70, dx=True, meds=["atorvastatin", "glipizide"], hba1c=6.4, creatinine=1.0, **DM_LABS), "DM_OVERTREATMENT", True),
]


@pytest.mark.parametrize("case,rule,should_fire", BOUNDARIES, ids=[c["case_id"] for c, _, _ in BOUNDARIES])
def test_threshold_boundary_through_pipeline(client, case, rule, should_fire):
    assert client.post("/api/cases", json={"cases": [case]}).status_code == 201
    an = client.post(f"/api/cases/{case['case_id']}/analyze").json()
    assert (rule in fired(an)) == should_fire, f"{case['case_id']}: {rule} fired={rule in fired(an)}, got {sorted(fired(an))}"
