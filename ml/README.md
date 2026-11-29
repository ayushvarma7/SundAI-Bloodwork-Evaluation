# ml/: NHANES pipeline, decision tree, evaluation

**Owner:** ML

## Data: NHANES 2017–March 2020 pre-pandemic (`P_` files)

**Start from the starter repo's table**: see [`../data/README.md`](../data/README.md) for setup, column names, and the extra tables to merge. The table below lists the underlying NHANES variables.

| File | Variables | Notes |
|---|---|---|
| `P_DEMO` | `RIDAGEYR` (80 = 80+), `RIAGENDR`, `RIDRETH3` (6 = NH Asian), `RIDEXPRG`, `WTMECPRP`, `SDMVPSU`, `SDMVSTRA` | 14,300 examined |
| `P_GHB` | `LBXGH` | ~9.7k non-missing; use the MEC weight |
| `P_GLU` | `LBXGLU`, `WTSAFPRP` | Fasting subsample, 5,090 records. **Drop rows with `WTSAFPRP == 0`** (268 people didn't fast) |
| `P_TRIGLY` | `LBDLDL` (missing if TG > 400), `LBDLDLM` (Martin-Hopkins), `LBXTR` | Fasting subsample |
| `P_HDL`, `P_TCHOL` | `LBDHDD`, `LBXTC` | |
| `P_INS` | `LBXIN` | Optional (HOMA-IR) |
| `P_ALB_CR` | `URDACT` (mg/g) | **New:** kidney rules |
| `P_BIOPRO` | `LBXSCR` (mg/dL) | **New:** eGFR (CKD-EPI 2021). Don't use `LBXSGL` for glucose |
| `P_BPXO` | `BPXOSY1-3`, `BPXODI1-3` | Use the mean of the available readings |
| `P_BMX` | `BMXBMI`, `BMXWAIST` | |
| `P_SMQ` | `SMQ020`, `SMQ040` | Ever / current smoker |
| `P_HSCRP` | `LBXHSCRP` | Optional context |
| `P_DIQ` | `DIQ010`, `DIQ160`, `DIQ180`, `DIQ050`, `DIQ070`, `DIQ275`, `DIQ280`, `DIQ291`, `DIQ360`, `DID341` | DIQ170/172/175 were **not collected** in this cycle |

**Cohort:** age ≥ 18, not pregnant (`RIDEXPRG != 1`).
**Weights:** `WTMECPRP` for A1c-only analyses and `WTSAFPRP` for anything using FPG or LDL/TG. Use the design variables for SEs if there's time; otherwise report unweighted results and say so.

## Experiments

**Rule:** the tree never gets HbA1c or FPG as features when the label is defined by HbA1c/FPG.

### E1: "Who should get tested?" (main tree result)
- **Label:** lab-defined dysglycemia = A1c ≥ 5.7 or FPG ≥ 100 (secondary: diabetes range, A1c ≥ 6.5 or FPG ≥ 126), among people **without** diagnosed diabetes.
- **Features:** age, sex, race/eth, BMI, waist, mean SBP/DBP, TG, HDL, smoking (optionally hs-CRP).
- **Model:** `DecisionTreeClassifier(max_depth=3–4, class_weight="balanced")`, stratified 70/30 split.
- **Comparators:** encode as boolean rules on the same people:
  - ADA screening: age ≥ 35, **or** BMI ≥ 25 (≥ 23 if Asian) + ≥ 1 risk factor available in the data (HDL < 35, TG > 250, BP ≥ 130/80, …)
  - USPSTF 2021: age 35–70 **and** BMI ≥ 25
- **Report:** sensitivity, specificity, and % flagged for the tree / ADA / USPSTF; pairwise κ; the people ADA catches and USPSTF misses (and vice versa); the tree splits next to the guideline cut-offs (e.g., tree waist split vs BMI 25).

### E2: Undiagnosed gap (headline number)
- Among adults without diagnosed diabetes: weighted % with lab-defined prediabetes who answer `DIQ160 != 1` (never told), and % with diabetes-range labs who answer `DIQ010 != 1`.
- Optionally break it down by `DIQ180` (tested in the past 3 years?).

### E3: Graders evidence (advice varies)
- Among people with diagnosed diabetes (`DIQ010 == 1`): the distribution of the A1c goal they were told (`DIQ291`; **check the codes first**); % with no A1c check in the past year (`DIQ275`); eye exam (`DIQ360`) and foot check (`DID341`) compared with the ADA annual standard.
- Output: one bar chart.

### E4: Gold-set scoring
- `score_gold_set.py`: runs the backend's rule engine on `gold_set/cases.jsonl` and reports action-set precision/recall/F1, exact match on retest interval, and top-priority match.

## Scripts

| Script | Output |
|---|---|
| `prepare_nhanes.py` | `data/processed/nhanes_dm.parquet` (columns named with the biomarker enum in `schemas/`) |
| `e1_screening_tree.py` | `results/e1_*.png`, `results/e1_metrics.json`, `models/tree.joblib` |
| `e2_undiagnosed.py` | `results/e2.json` |
| `e3_advice_variation.py` | `results/e3.png` |
| `predict.py` | `predict(panel) -> {risk, path}` for the backend |
| `score_gold_set.py` | `results/e4.json` |

## Timeline

- **11:30** Merged cohort N posted to the team (total / with A1c / fasting).
- **1:00** `prepare_nhanes.py` done.
- **2:30** E1 + E2 done; `predict.py` handed to CS 1.
- **4:30** E3 chart.
- **5:30** E4 score + `results/summary.md`.

## How to run (E1–E3)

```bash
python ml/build_nhanes_diabetes.py   # base parquet + P_DEMO/BMX/BPXO/SMQ/MCQ/DIQ from the nhanes-snapshot mirror
cd ml && python e2_undiagnosed.py && python e1_tree.py && python e3_a1c_goals.py
```

Outputs in `ml/results/`: `e1_metrics.json`, `e1_tree.png`, `e1_tree_rules.txt`, `e1_comparison.png`, `e2_undiagnosed.json`, `e3_a1c_goals.json`, `e3_a1c_goals.png`. Weighted estimates use `WTMECPRP` (A1c) / `WTSAFPRP` (fasting glucose) with Taylor-linearized CIs (`SDMVPSU`, `SDMVSTRA`; `survey.py`).

## E1 validation (use these numbers)

`python ml/e1_validation.py` -> `ml/results/e1_validation.json`, `e1_validation.png`

- **Nested cross-validation:** outer 5 folds for the estimates; inner 5-fold grid search picks the tree's `max_depth` (2-6) and `min_samples_leaf` (25-200) by balanced accuracy. Settings are never chosen on test data.
- **Grouped by survey cluster** (`SDMVSTRA` x `SDMVPSU`, 49 clusters): no cluster appears in both train and test.
- **Hill-compliant:** the lab-to-action held-out people (2,463) are regenerated from `lab-action-datasets/scripts/build_hill_splits.py` (seed 20261129, same 8,209-person core-panel table in SEQN order) and excluded; 2,073 of them were in the E1 population. A model trained this way may be submitted to the hill.
- **Under-35 tree:** trained only on adults under 35, tuned the same way.

Survey-weighted mean ± SD across the 5 outer folds:

| | Sensitivity | Specificity | Yield | AUROC |
|---|---|---|---|---|
| All adults: tree | 0.73 ± 0.05 | 0.57 ± 0.07 | 0.58 ± 0.01 | 0.70 ± 0.03 |
| All adults: ADA | 0.91 ± 0.02 | 0.29 ± 0.03 | 0.50 ± 0.02 | |
| All adults: USPSTF | 0.57 ± 0.03 | 0.65 ± 0.04 | 0.56 ± 0.02 | |
| Under 35: all-ages tree | 0.29 ± 0.11 | 0.89 ± 0.06 | 0.47 ± 0.11 | 0.67 ± 0.04 |
| Under 35: under-35 tree | 0.59 ± 0.13 | 0.64 ± 0.06 | 0.35 ± 0.03 | 0.65 ± 0.03 |
| Under 35: ADA | 0.49 ± 0.13 | 0.68 ± 0.05 | 0.34 ± 0.09 | |
| Under 35: USPSTF | 0.00 | 1.00 | n/a | |

The single 70/30 split in `e1_tree.py` gave ADA 0.60 in under-35s; the cross-validated estimate is 0.49 ± 0.13, so quote that. The under-35 differences between ADA and the under-35 tree are within the fold-to-fold spread.

## Figures for slides

`cd ml && python figures.py` (after `e1_validation.py`) writes to `ml/results/`:

| File | Shows |
|---|---|
| `fig1_never_told.png` | E2: share never told, 95% CIs |
| `fig2_cv_folds.png` | E1: every CV fold as a dot, mean ± SD, all adults and under 35 |
| `fig3_roc.png` | E1: tree ROC per fold, ADA / USPSTF operating points |
| `fig4_tradeoff.png` | E1: share screened vs share of dysglycemia found |
| `fig5_synthetic_trajectories.png` | Rules firing by scenario and visit (96 synthetic patients × 4 visits) |
| `fig6_rule_frequency_nhanes.png` | Survey-weighted share of US adults for whom each rule fires |
