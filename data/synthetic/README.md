# data/synthetic/: multi-visit diabetes trajectories (SYNTHETIC)

> ⚠️ **Every visit here is fictional.** Patients start from real NHANES 2017–2020 adults (age, sex, race, lipids, kidney markers), then are evolved through scripted clinical scenarios. Use this data to test and demo how the rules and plans change over time, never as evidence about real patients. Each record carries `"synthetic": true`.

NHANES has one blood draw per person, so it can't show change over time. These trajectories fill that gap.

## Files

| File | What it is |
|---|---|
| `generate_trajectories.py` | The generator (deterministic, `SEED = 20261129`). Re-run it to rebuild the other files |
| `patients.json` | `{"cases": [...]}`: **one record per visit**, accepted as-is by `POST /api/cases` |
| `visits.csv` | The same data flattened, one row per visit, for analysis and plots |
| `scenarios.json` | Scenario definitions plus the patient IDs in each one |

Regenerate from the repo root:

```bash
uv run --with pandas --with pyarrow --with numpy python data/synthetic/generate_trajectories.py
```

Load into the app (backend running):

```bash
curl -X POST localhost:8000/api/cases -H 'content-type: application/json' --data @data/synthetic/patients.json
```

## Contents: 96 patients × 4 visits = 384 panels over 2–3.4 years, 8 patients per scenario

| Scenario (`scenario`) | Phase path | Rules that fire, by visit (current rule table) |
|---|---|---|
| `normal_pre_dm` | normal → prediabetes → diabetes (undiagnosed) → diagnosed, controlled | — · PRE_A1C · DM_RANGE_A1C · — |
| `normal_dm_rapid` | normal → diabetes (undiagnosed) → diagnosed, above goal → controlled | — · DM_RANGE_A1C · DM_A1C_ABOVE_GOAL · — |
| `pre_dm` | prediabetes → prediabetes → diabetes (undiagnosed) → diagnosed | PRE_A1C · PRE_A1C · DM_RANGE_A1C · — |
| `severe_to_controlled` | severe (A1c ~10.6) → above goal → near/at goal (treatment escalated) | SAFETY + ABOVE_GOAL · ABOVE_GOAL · ABOVE_GOAL · — |
| `new_onset_severe` | undiagnosed A1c > 11 → diagnosed + insulin → above goal → controlled | SAFETY + DM_RANGE · SAFETY + ABOVE_GOAL · ABOVE_GOAL · — |
| `controlled_to_uncontrolled` | controlled → above goal → above goal → severe (no treatment change) | — · ABOVE_GOAL · ABOVE_GOAL · ABOVE_GOAL |
| `relapse_recovery` | controlled → stops meds, severe → restarts → controlled | — · ABOVE_GOAL · ABOVE_GOAL · — |
| `pre_to_normal` | prediabetes → normal (lifestyle, weight loss) | PRE_A1C · PRE_A1C · — · — |
| `dm_kidney_progression` | UACR 20 → 48 → 110 → 260 mg/g, eGFR 80 → 55 | ABOVE_GOAL · + DM_UACR from visit 2 onward |
| `overtreated_elderly` | age 72–80 on insulin + sulfonylurea; A1c 7.4 → 5.6 | ABOVE_GOAL · — · — · — *(no rule yet for overtreatment)* |
| `stable_normal` | normal throughout (control) | none |
| `stable_pre` | prediabetes throughout (control) | PRE_A1C every visit |

A few patients per scenario take a slightly different path because of realistic noise near a threshold (for example a final A1c of 6.9 vs 7.1).

## Record shape (one visit)

```json
{
  "case_id": "syn-normal_pre_dm-01-v3",
  "label": "SYN Normal → prediabetes → diabetes #01 · visit 3/4",
  "panel_date": "2026-04-18",
  "patient": {"age": 62.9, "sex": "F", "race_ethnicity": "nh_white", "bmi": 28.0, "sbp": 129, "dbp": 80,
              "has_diabetes": false, "medications": []},
  "labs": [{"name": "hba1c", "value": 6.7, "unit": "%"}, {"name": "fasting_glucose", "value": 160, "unit": "mg/dL"},
           "... ldl_c, hdl_c, triglycerides, total_cholesterol, uacr, creatinine ..."],
  "notes": "SYNTHETIC. Scenario: ...",
  "synthetic": true, "series_id": "syn-normal_pre_dm-01", "scenario": "normal_pre_dm",
  "visit": 3, "n_visits": 4, "phase": "diabetes_range_undiagnosed", "baseline_nhanes_seqn": 114926
}
```

When ingested, the backend keeps `series_id`, `scenario`, `visit`, `phase` and `synthetic` in `PatientCase.extra`. Group by `extra.series_id` and sort by `panel_date` to get one patient's timeline. eGFR is computed by the backend from creatinine (CKD-EPI 2021).

## How values are generated (deliberately simple)

| Marker | Model |
|---|---|
| HbA1c | Scenario target per visit + N(0, 0.08), clipped to the intended range (normal < 5.7, prediabetes 5.7–6.4, diabetes ≥ 6.5) |
| Fasting glucose | (ADAG eAG(A1c) − 15) × lognormal noise. It occasionally disagrees with A1c, as in real life |
| Triglycerides / HDL | Real NHANES baseline; TG rises and HDL falls as A1c worsens |
| LDL | Real baseline; −40% once a statin is started |
| UACR / eGFR | Real baseline with small noise and eGFR −1/yr; kidney scenario follows set targets |
| BMI / BP | Scenario trend (gain with progression, loss with control); BP drops when an ACE inhibitor starts |
| Diagnosis / meds | Undiagnosed diabetes-range result → confirmation visit → diagnosis plus metformin and statin; escalation per scenario |

Checks on the generated data: no A1c below 4%; A1c–glucose correlation 0.93; largest eGFR change between visits ≈ 11; every record ingests with no errors. By comparison, raw Synthea output had 17% of A1c values below 4%, eGFR jumps over 100 and an A1c–glucose correlation of 0.06.
