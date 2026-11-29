# ADR-006: NHANES input built from CDC files; windows follow the codebook

Status: accepted · 2026-11-29 · Phase 5

## Source

The `lab-action-datasets` repo (and its `scripts/build_nhanes_2017_2020.py`) was not available. **Decision:**
`scripts/build_nhanes_2017_2020.py` downloads the public 2017–March 2020 pre-pandemic `P_*.XPT` files and codebook
pages from CDC. It writes `data/nhanes_2017_2020_adults.csv`: examined adults only (`RIDSTATR = 2`,
`RIDAGEYR ≥ 18`), 8,965 rows, 50 columns. It also writes `data/nhanes_codebook.json` (labels, question text,
value codes per column).

Differences from the repo the doc assumed:
* The repo re-samples toward a younger, healthier mix (bias B4). Our CSV is the unweighted examined-adult
  population. Test samples come from `tests/fixtures/nhanes_sample_recipe.yaml`: seed 42, n = 200, with min,
  max and missing rows guaranteed for 7 strata.
* Prescriptions (`P_RXQ_RX`, one row per drug) are aggregated into one JSON column `RX_LIST`.
* SAS XPT stores 0 as ~5.4e-79; the builder snaps these to 0.

## Mapping

All 50 columns are in `mappings/nhanes_2017_2020.yaml`: mapped, attached as attributes (the six-month exam
period, alternative LDL equations, the hs-CRP detection-limit code), routed to the eval store (weights and design
variables), or ignored with a reason (`RIDSTATR`). Value codes and units were checked against the CDC codebook.

## Valid-time windows follow the question wording

Phase 5 says advice answers get "a 12-month window before the exam". The codebook shows that is true for
`MCQ366A–D` ("During the past 12 months…") but **not** for `BPQ040A` and `BPQ090D`, which ask whether the patient
was **ever** told to take medicine. Each column therefore carries `window: ever | past_12_months | past_30_days |
now`:
* `ever` → open start, end at cycle end.
* `past_12_months` → [cycle start − 12 months, cycle end].
* `now` → the exam window.

Every window has precision `cycle`. All advice answers stay `kind: reported, label_role: reported_action`, never
`clinician_action`, and are not linked to any lab.

## Other choices

* Yes/No/Refused/Don't know → present/absent/unknown/unknown. The original code is kept so N2 can rebuild it.
  Blank → no fact.
* Dual SI columns (`LBDTCSI`, …) produce no fact of their own (N4). They are rebuilt from the canonical value
  for the round-trip check.
* Canonical units: chemistry in SI (mmol/L, µmol/L, HbA1c mmol/mol), haematology conventional (g/dL, 10*3/uL).
