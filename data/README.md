# data/

Local datasets. Everything under `raw/` and `processed/` is git-ignored, so **never commit data files**. Only this README and the scripts go into git.

```
data/
├── raw/          nhanes_2017_2020_adults.csv (from the starter repo) + extra NHANES tables
└── processed/    nhanes_dm.parquet (output of ml/prepare_nhanes.py)
```

## 1. Source: `lab-action-datasets`

**Repo:** https://github.com/sergeicu/lab-action-datasets

This repo builds a one-row-per-adult table from **NHANES 2017–March 2020 (pre-pandemic)** CDC public files. It downloads them from the [`nhanes-snapshot`](https://github.com/deepayan/nhanes-snapshot) CSV mirror, about 2 MB in total. It is also the Autolab **`lab-to-action` hill** (see §5).

Useful files in that repo:

| File | What it is |
|---|---|
| `scripts/build_nhanes_2017_2020.py` | Builds the adult table (9,693 × 83) |
| `scripts/build_hill_splits.py` | Builds the hill's 70/15/15 train/dev/final split (seed `20261129`) |
| `docs/data-sources.md` | A survey of other lab + action datasets (NAMCS, Arivale, …) |
| `docs/enrichment-plan.md` | Their proposal: rules vs a usual-care model vs an LLM, then study where they disagree. It matches our plan |
| `submissions/*/predict.py` | Example hill submissions (logistic, gradient boosting, stacks) |

## 2. Getting the data

```bash
# from the parent folder of this repo
git clone https://github.com/sergeicu/lab-action-datasets.git
cd lab-action-datasets
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/build_nhanes_2017_2020.py \
  --out ../SundAI-Bloodwork-Evaluation/data/raw/nhanes_2017_2020_adults.csv
```

Expected output:

```
adults: 9,693
adults with core panel: 8,209
  ...also have fasting LDL/TG/glucose/insulin: 4,023
HbA1c 5.7-6.4, no diabetes dx: n=2,119; told_prediabetes=406, ...
HbA1c >= 6.5: n=1,130; told_diabetes=856, ...
```

The script caches the raw tables in `lab-action-datasets/data/raw/*.csv.xz`. Our `ml/prepare_nhanes.py` can reuse the same loader for the extra tables in §4.

## 3. Columns we use

**Cohort:** adults ≥ 18 (already filtered by the script). Exclude pregnancy after adding `RIDEXPRG` (§4).

| Our biomarker (`schemas/`) | Column | Unit | Adults with a value | Notes |
|---|---|---|---|---|
| `hba1c` | `hba1c_pct` | % | 8,464 | |
| `fasting_glucose` | `glucose_fasting_mg_dl` | mg/dL | 4,173 | **Keep only `wt_fasting > 0` (3,956).** The rest didn't fast. Don't use `glucose_serum_mg_dl` for diagnosis |
| `ldl_c` | `ldl_friedewald_mg_dl` (alt: `ldl_nih_mg_dl`) | mg/dL | 4,068 | Fasting subsample; Friedewald is missing when TG > 400 |
| `triglycerides` | `triglycerides_mg_dl` | mg/dL | 4,100 | Fasting subsample |
| `hdl_c` | `hdl_mg_dl` | mg/dL | 8,298 | |
| `total_cholesterol` | `total_chol_mg_dl` | mg/dL | 8,298 | |
| `uacr` | `urine_alb_creat_mg_g` | mg/g | 8,729 | |
| `creatinine` → `egfr` | `creatinine_mg_dl` | mg/dL | 8,257 | eGFR via CKD-EPI 2021 (race-free) |
| `fasting_insulin` | `insulin_uu_ml` | µU/mL | 4,079 | Optional (HOMA-IR) |
| `hs_crp` | `hscrp_mg_l` | mg/L | 8,237 | Optional context |

| Context / label | Column | Coding |
|---|---|---|
| Age, sex | `age` (80 = 80+), `sex` | `M` / `F` |
| Race/ethnicity | `race_eth` | NHANES `RIDRETH3` codes; **6 = Non-Hispanic Asian** (1,172 adults) |
| Known diabetes | `told_diabetes` | 1 = yes; "borderline" (3) was mapped to 0 |
| Told prediabetes | `told_prediabetes` | 1 / 0 |
| Diabetes meds | `taking_insulin`, `taking_diabetes_pills`, `rx_metformin`, `rx_insulin` | 1 / 0 |
| Lifestyle advice | `told_control_weight`, `told_increase_exercise`, … | 1 / 0; past 12 months, not tied to a lab result |
| Weights | `wt_exam` (A1c analyses), `wt_fasting` (FPG / LDL / TG analyses) | |

## 4. Missing: add these in `ml/prepare_nhanes.py`

The tables below aren't in the starter script, but they are on the same mirror (`https://raw.githubusercontent.com/deepayan/nhanes-snapshot/main/data/<TABLE>.csv.xz`, all confirmed to exist). Merge them on `SEQN`.

| Table | Variables | Needed for |
|---|---|---|
| `P_BMX` | `BMXBMI`, `BMXWAIST` | ADA/USPSTF screening, metformin rule, METSYN |
| `P_BPXO` | `BPXOSY1-3`, `BPXODI1-3` (average the readings) | `DM_BP`, METSYN |
| `P_SMQ` | `SMQ020`, `SMQ040` | Risk factor |
| `P_DEMO` | `RIDEXPRG` | Exclude pregnancy |
| `P_DIQ` | `DIQ291`, `DIQ275`, `DIQ180`, `DIQ360`, `DID341` | E2/E3 (what people were told) |

`DIQ291` (the A1c goal the doctor gave, asked of people with diagnosed diabetes). Codes per the CDC codebook; confirm before charting:

| Code | Meaning | n |
|---|---|---|
| 1 | < 6% | 428 |
| 2 | < 7% | 394 |
| 3 | < 8% | 69 |
| 4 | < 9% | 7 |
| 5 | < 10% | 15 |
| 6 | Provider did not specify | 162 |
| 77 / 99 | Refused / don't know | 2 / 144 |

## 5. Key counts (unweighted)

| Group | n |
|---|---|
| Diagnosed diabetes | 1,423 |
| ↳ A1c ≥ 7 | 647 |
| ↳ UACR ≥ 30 | 457 |
| No dx, A1c 5.7–6.4 (prediabetes range) | 2,185 |
| ↳ ever told prediabetes | **412 (19%)** |
| No dx, A1c ≥ 6.5 | 285 |
| No dx, A1c ≥ 6.5 **and** FPG ≥ 126 | 89 |
| No dx, A1c and FPG discordant (exactly one above threshold) | 141 |
| A1c > 10 or FPG ≥ 300 (safety) | 138 |
| On metformin with prediabetes-range A1c | 49 |

## 6. The `lab-to-action` hill (Autolab)

- **Task:** predict 8 binary "usual care" labels from age, sex, and 47 labs: `told_control_weight`, `told_increase_exercise`, `told_reduce_salt`, `told_reduce_fat_calories`, `told_take_chol_meds`, `told_prediabetes`, `rx_statin`, `rx_metformin`.
- **Split:** 70% train (public) / 15% dev / 15% final (private), drawn from the 8,209 adults with the core panel. `heldout_seqn.csv` lists the held-out people. **Exclude them** from anything we train if we want to submit.
- **Metric:** macro AUROC (plus mean log loss). Best reported score is 0.79; for the diabetes labels, `told_prediabetes` scores 0.72 and `rx_metformin` 0.96.
- **How we use it:** these labels record **what doctors actually did**, which often means under-treatment, **not what the guideline says**. We compare our rule engine with them (where do guideline and usual care diverge?), and we can optionally submit our tree.

## 7. What is *not* in the data (don't invent it)

- **Guideline-correct actions.** These come from the hand-labeled `gold_set/`.
- **Repeat or confirmation tests.** There is one blood draw per person, so list this as a limitation.
- **Panel dates.** Use the demo date as `panel_date`.
- **Demo patients.** Prefer real NHANES rows (cite the `SEQN`) over made-up values.
