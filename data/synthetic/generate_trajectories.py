"""Generate SYNTHETIC multi-visit diabetes trajectories for testing how rules evolve over time.

Every patient starts from a REAL NHANES 2017-2020 adult (age, sex, race, lipids, kidney
markers) and is then evolved through a named clinical scenario with internally consistent
biomarkers. All visits are fictional and flagged "synthetic": true.

Usage (from repo root):
    uv run --with pandas --with pyarrow --with numpy python data/synthetic/generate_trajectories.py

Writes, next to this file:
    patients.json   {"cases": [...]}: one record per visit, accepted as-is by POST /api/cases
    visits.csv      one row per visit (flat; for analysis/ML)
    scenarios.json  scenario definitions + per-scenario patient ids

Biomarker model (kept deliberately simple and transparent):
    fasting glucose = (ADAG eAG(A1c) - 15 mg/dL) * lognormal noise    (eAG = 28.7*A1c - 46.7)
    triglycerides   = baseline * exp(0.15 * (A1c - A1c_0)) * noise
    HDL             = baseline - 1.5 * (A1c - A1c_0) + noise
    LDL             = baseline * noise, * 0.6 once a statin is started
    total chol.     = LDL + HDL + TG/5 (Friedewald-consistent)
    eGFR            = baseline - ~1/yr (or scenario targets); creatinine solved from CKD-EPI 2021
    UACR            = baseline * noise (or scenario targets)
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NHANES = ROOT / "data" / "processed" / "nhanes_dm.parquet"
SEED = 20261129
N_PER_SCENARIO = 8
TODAY = date(2026, 11, 29)

RACE = {1: "mexican_american", 2: "other_hispanic", 3: "nh_white", 4: "nh_black", 6: "nh_asian", 7: "other"}
METFORMIN, STATIN, GLP1, SGLT2 = "metformin", "atorvastatin", "semaglutide", "empagliflozin"
DPP4, INSULIN, SU, ACEI = "sitagliptin", "insulin glargine", "glipizide", "lisinopril"

# Each scenario: per-visit A1c targets, diagnosis flags, medication lists and day gaps.
# Optional: uacr / egfr targets, bmi trend (kg/m2 per year), baseline pool and age range.
SCENARIOS: list[dict] = [
    dict(id="normal_pre_dm", title="Normal → prediabetes → diabetes",
         story="Gradual progression with weight gain; diabetes-range result confirmed 30 days later and treatment started.",
         a1c=[5.4, 6.0, 6.8, 6.9], dx=[0, 0, 0, 1], gaps=[0, 365, 365, 30],
         meds=[[], [], [], [METFORMIN, STATIN]], bmi_trend=0.9, pool="normal"),
    dict(id="normal_dm_rapid", title="Normal → diabetes (rapid onset)",
         story="Normal A1c, then diabetes range 18 months later; confirmed, treated, improving.",
         a1c=[5.4, 7.6, 7.8, 6.9], dx=[0, 0, 1, 1], gaps=[0, 540, 21, 180],
         meds=[[], [], [METFORMIN, STATIN], [METFORMIN, STATIN]], bmi_trend=1.2, pool="normal"),
    dict(id="pre_dm", title="Prediabetes → diabetes",
         story="Prediabetes not reversed; crosses into diabetes range and is confirmed.",
         a1c=[6.0, 6.3, 6.8, 6.9], dx=[0, 0, 0, 1], gaps=[0, 365, 365, 30],
         meds=[[], [], [], [METFORMIN, STATIN]], bmi_trend=0.6, pool="pre"),
    dict(id="severe_to_controlled", title="Severe diabetes → controlled",
         story="Known diabetes, uncontrolled; treatment escalated (GLP-1, then SGLT2) until at goal.",
         a1c=[10.6, 8.7, 7.4, 6.8], dx=[1, 1, 1, 1], gaps=[0, 120, 240, 450],
         meds=[[METFORMIN], [METFORMIN, GLP1, STATIN], [METFORMIN, GLP1, SGLT2, STATIN], [METFORMIN, GLP1, SGLT2, STATIN]],
         bmi_trend=-1.5, pool="dm_severe"),
    dict(id="new_onset_severe", title="New-onset severe diabetes → controlled",
         story="Undiagnosed with A1c > 10 (safety flag); confirmed within a week, started insulin + metformin, controlled.",
         a1c=[11.4, 11.1, 8.2, 6.9], dx=[0, 1, 1, 1], gaps=[0, 7, 120, 600],
         meds=[[], [METFORMIN, INSULIN, STATIN], [METFORMIN, INSULIN, STATIN], [METFORMIN, STATIN]],
         bmi_trend=-0.8, pool="pre"),
    dict(id="controlled_to_uncontrolled", title="Controlled → deteriorating diabetes",
         story="At goal on metformin; progressive loss of control without treatment change (clinical inertia).",
         a1c=[6.8, 7.3, 8.2, 9.6], dx=[1, 1, 1, 1], gaps=[0, 240, 240, 240],
         meds=[[METFORMIN, STATIN]] * 4, bmi_trend=0.8, pool="dm_controlled"),
    dict(id="relapse_recovery", title="Relapse and recovery",
         story="Controlled, stops medication (lost to follow-up), relapses, restarts with add-on therapy.",
         a1c=[6.9, 9.0, 7.8, 7.0], dx=[1, 1, 1, 1], gaps=[0, 365, 120, 240],
         meds=[[METFORMIN, STATIN], [], [METFORMIN, DPP4, STATIN], [METFORMIN, DPP4, STATIN]],
         bmi_trend=0.3, pool="dm_controlled"),
    dict(id="pre_to_normal", title="Prediabetes → normal (lifestyle reversal)",
         story="Joins a lifestyle program; weight loss returns A1c to the normal range.",
         a1c=[6.2, 5.9, 5.6, 5.5], dx=[0, 0, 0, 0], gaps=[0, 365, 365, 365],
         meds=[[], [], [], []], bmi_trend=-1.3, pool="pre"),
    dict(id="dm_kidney_progression", title="Diabetes with kidney progression",
         story="Moderately controlled diabetes; albuminuria appears and rises, eGFR declines; ACE inhibitor then SGLT2 added.",
         a1c=[7.6, 7.8, 7.7, 7.9], dx=[1, 1, 1, 1], gaps=[0, 180, 180, 365],
         meds=[[METFORMIN, STATIN], [METFORMIN, STATIN], [METFORMIN, STATIN, ACEI], [METFORMIN, STATIN, ACEI, SGLT2]],
         uacr=[20, 48, 110, 260], egfr=[80, 72, 64, 55], bmi_trend=0.2, pool="dm_controlled"),
    dict(id="overtreated_elderly", title="Overtreated older adult",
         story="Older adult on insulin + sulfonylurea; A1c driven below 6% (hypoglycemia risk, de-intensification candidate).",
         a1c=[7.4, 6.6, 6.0, 5.6], dx=[1, 1, 1, 1], gaps=[0, 240, 240, 300],
         meds=[[INSULIN, SU, STATIN]] * 4, bmi_trend=-0.4, pool="dm_controlled", age=(72, 80)),
    dict(id="stable_normal", title="Stable normal (control)",
         story="Normal glycemia throughout; routine screening only.",
         a1c=[5.2, 5.3, 5.2, 5.3], dx=[0, 0, 0, 0], gaps=[0, 365, 365, 365],
         meds=[[], [], [], []], bmi_trend=0.1, pool="normal"),
    dict(id="stable_pre", title="Stable prediabetes (control)",
         story="Prediabetes that neither progresses nor reverses.",
         a1c=[6.0, 6.1, 6.0, 6.2], dx=[0, 0, 0, 0], gaps=[0, 365, 365, 365],
         meds=[[], [], [], []], bmi_trend=0.2, pool="pre"),
]


# ---------------------------------------------------------------- helpers

def egfr_ckd_epi_2021(scr: float, age: float, sex: str) -> float:
    k, a = (0.7, -0.241) if sex == "F" else (0.9, -0.302)
    v = 142 * min(scr / k, 1) ** a * max(scr / k, 1) ** -1.200 * 0.9938 ** age
    return v * (1.012 if sex == "F" else 1)


def creatinine_for(egfr: float, age: float, sex: str) -> float:
    lo, hi = 0.2, 15.0                      # eGFR decreases monotonically with creatinine
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if egfr_ckd_epi_2021(mid, age, sex) > egfr else (lo, mid)
    return round((lo + hi) / 2, 2)


def phase(a1c: float, dx: bool, age: float, meds: list[str]) -> str:
    if not dx:
        return "normal" if a1c < 5.7 else "prediabetes" if a1c < 6.5 else "diabetes_range_undiagnosed"
    if a1c < 6.0 and age >= 65 and ({INSULIN, SU} & set(meds)):
        return "diabetes_possible_overtreatment"
    return "diabetes_severe" if a1c >= 9 else "diabetes_above_goal" if a1c >= 7 else "diabetes_controlled"


BANDS = {"normal": (4.6, 5.6), "prediabetes": (5.7, 6.4), "diabetes": (6.5, 14.5)}


def band(target: float) -> tuple[float, float]:
    return BANDS["normal"] if target < 5.7 else BANDS["prediabetes"] if target < 6.5 else BANDS["diabetes"]


def baseline_pools(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    full = df[df.hba1c_pct.notna() & df.ldl_friedewald_mg_dl.notna() & df.hdl_mg_dl.notna()
              & df.triglycerides_mg_dl.notna() & df.urine_alb_creat_mg_g.notna() & df.creatinine_mg_dl.notna()
              & (df.age.between(35, 79)) & (df.urine_alb_creat_mg_g < 30) & df.race_eth.isin(RACE)]
    dm_meds = (full.rx_metformin == 1) | (full.rx_insulin == 1) | (full.taking_diabetes_pills == 1)
    dx = (full.told_diabetes == 1) | dm_meds
    return {
        "normal": full[~dx & (full.hba1c_pct < 5.7)],
        "pre": full[~dx & full.hba1c_pct.between(5.7, 6.4)],
        "dm_severe": full[dx & (full.hba1c_pct >= 8.5)],
        "dm_controlled": full[dx & full.hba1c_pct.between(6.3, 7.8)],
    }


# ---------------------------------------------------------------- generator

def generate() -> tuple[list[dict], list[dict]]:
    rng = np.random.default_rng(SEED)
    pools = baseline_pools(pd.read_parquet(NHANES))
    records, rows = [], []

    for sc in SCENARIOS:
        pool = pools[sc["pool"]]
        if "age" in sc:
            pool = pool[pool.age.between(*sc["age"])] if len(pool[pool.age.between(*sc["age"])]) >= N_PER_SCENARIO else pool
        base_rows = pool.sample(N_PER_SCENARIO, random_state=int(rng.integers(1e9)))
        for i, (_, b) in enumerate(base_rows.iterrows(), start=1):
            series_id = f"syn-{sc['id']}-{i:02d}"
            sex = b.sex
            age0 = float(sc["age"][0] + rng.integers(0, sc["age"][1] - sc["age"][0] + 1)) if "age" in sc else float(b.age)
            race = RACE[int(b.race_eth)]
            bmi0 = float(rng.normal({"normal": 25.5, "pre": 29.0}.get(sc["pool"], 31.5), 2.5))
            sbp0, dbp0 = float(rng.normal(124, 9)), float(rng.normal(78, 6))
            ldl0, hdl0, tg0 = float(b.ldl_friedewald_mg_dl), float(b.hdl_mg_dl), float(b.triglycerides_mg_dl)
            uacr0 = float(b.urine_alb_creat_mg_g)
            egfr0 = egfr_ckd_epi_2021(float(b.creatinine_mg_dl), age0, sex)

            # dates: spread starts so the last visit is <= TODAY
            total = sum(sc["gaps"])
            latest_start = TODAY - timedelta(days=int(total * 1.1) + 14)
            start = latest_start - timedelta(days=int(rng.integers(0, 240)))
            dates, d = [], start
            for g in sc["gaps"]:
                jitter = int(rng.normal(0, g * 0.06)) if g > 60 else 0
                d = d + timedelta(days=max(0, g + jitter))
                dates.append(d)

            a1c0 = None
            statin_on = False
            n = len(sc["a1c"])
            for k in range(n):
                years = (dates[k] - dates[0]).days / 365.25
                lo, hi = band(sc["a1c"][k])
                a1c = round(float(np.clip(sc["a1c"][k] + rng.normal(0, 0.08), lo, hi)), 1)
                a1c0 = a1c if a1c0 is None else a1c0
                meds = list(sc["meds"][k])
                dx = bool(sc["dx"][k])
                age = round(age0 + years, 1)
                statin_on = statin_on or STATIN in meds

                eag = 28.7 * a1c - 46.7
                fpg = round(max(70.0, (eag - 15) * rng.lognormal(0, 0.11)))   # real-world A1c/FPG scatter (r ~0.8)
                tg = round(max(40.0, tg0 * np.exp(0.15 * (a1c - a1c0)) * rng.lognormal(0, 0.08)))
                hdl = round(max(25.0, hdl0 - 1.5 * (a1c - a1c0) + rng.normal(0, 2)))
                ldl = round(max(40.0, ldl0 * rng.lognormal(0, 0.06) * (0.6 if statin_on else 1.0)))
                tc = round(ldl + hdl + tg / 5)
                uacr = sc["uacr"][k] * rng.lognormal(0, 0.08) if "uacr" in sc else min(28.0, uacr0 * rng.lognormal(0, 0.2))
                egfr = sc["egfr"][k] + rng.normal(0, 1.5) if "egfr" in sc else egfr0 - 1.0 * years + rng.normal(0, 2)
                creat = creatinine_for(egfr, age, sex)
                bmi = round(bmi0 + sc["bmi_trend"] * years + rng.normal(0, 0.3), 1)
                bp_drop = 8 if ACEI in meds else 0
                sbp = round(sbp0 + 1.5 * years + 2 * max(0, a1c - 7) - bp_drop + rng.normal(0, 4))
                dbp = round(dbp0 + 0.5 * years - bp_drop / 2 + rng.normal(0, 3))
                ph = phase(a1c, dx, age, meds)

                case_id = f"{series_id}-v{k + 1}"
                labs = [
                    {"name": "hba1c", "value": a1c, "unit": "%"},
                    {"name": "fasting_glucose", "value": fpg, "unit": "mg/dL"},
                    {"name": "ldl_c", "value": ldl, "unit": "mg/dL"},
                    {"name": "hdl_c", "value": hdl, "unit": "mg/dL"},
                    {"name": "triglycerides", "value": tg, "unit": "mg/dL"},
                    {"name": "total_cholesterol", "value": tc, "unit": "mg/dL"},
                    {"name": "uacr", "value": round(uacr, 1), "unit": "mg/g"},
                    {"name": "creatinine", "value": creat, "unit": "mg/dL"},
                ]
                records.append({
                    "case_id": case_id,
                    "label": f"SYN {sc['title']} #{i:02d} · visit {k + 1}/{n}",
                    "panel_date": dates[k].isoformat(),
                    "patient": {"age": age, "sex": sex, "race_ethnicity": race, "bmi": bmi, "sbp": sbp, "dbp": dbp,
                                "has_diabetes": dx, "medications": meds},
                    "labs": labs,
                    "notes": f"SYNTHETIC. Scenario: {sc['title']}. {sc['story']}",
                    "synthetic": True,
                    "series_id": series_id,
                    "scenario": sc["id"],
                    "visit": k + 1,
                    "n_visits": n,
                    "phase": ph,
                    "baseline_nhanes_seqn": int(b.SEQN),
                })
                rows.append({"series_id": series_id, "scenario": sc["id"], "visit": k + 1, "panel_date": dates[k].isoformat(),
                             "days_from_first": (dates[k] - dates[0]).days, "age": age, "sex": sex, "race_ethnicity": race,
                             "has_diabetes": dx, "phase": ph, "hba1c": a1c, "fasting_glucose": fpg, "ldl_c": ldl,
                             "hdl_c": hdl, "triglycerides": tg, "total_cholesterol": tc, "uacr": round(uacr, 1),
                             "creatinine": creat, "egfr": round(egfr_ckd_epi_2021(creat, age, sex), 1), "bmi": bmi,
                             "sbp": sbp, "dbp": dbp, "medications": "; ".join(meds),
                             "baseline_nhanes_seqn": int(b.SEQN)})
    return records, rows


def main() -> None:
    records, rows = generate()
    (HERE / "patients.json").write_text(json.dumps({"cases": records}, indent=1) + "\n")
    pd.DataFrame(rows).to_csv(HERE / "visits.csv", index=False)
    meta = [{k: v for k, v in sc.items() if k in ("id", "title", "story", "a1c", "gaps")}
            | {"series_ids": sorted({r["series_id"] for r in rows if r["scenario"] == sc["id"]})} for sc in SCENARIOS]
    (HERE / "scenarios.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"{len({r['series_id'] for r in rows})} patients, {len(rows)} visits, {len(SCENARIOS)} scenarios")


if __name__ == "__main__":
    main()
