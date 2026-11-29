# ml/: Decision-tree baseline + evaluation

**Owner:** ML

## Goal

1. Train an interpretable **decision tree** on real population data (NHANES).
2. Measure **where it agrees with the guideline rule engine and where it disagrees**.
3. Score the full system against `gold_set/`.

## Data: NHANES 2015–2016 (`_I` files), to be confirmed

| File | Variables |
|---|---|
| `DEMO_I` | `SEQN`, `RIDAGEYR`, `RIAGENDR`, survey weights |
| `TRIGLY_I` | `LBDLDL`, `LBXTR` (fasting subsample) |
| `HDL_I` | `LBDHDD` |
| `TCHOL_I` | `LBXTC` |
| `APOB_I` | `LBXAPB` (verify it exists for this cycle) |
| `HSCRP_I` | `LBXHSCRP` (verify the cycle) |
| `GHB_I` | `LBXGH` |
| `GLU_I` | `LBXGLU` (fasting subsample) |
| `MCQ_I` | `MCQ160C/E/F` (CHD / heart attack / stroke), for an outcome label |
| `BPQ_I` | `BPQ090D` / `BPQ100D` (told to take / taking cholesterol meds), a confounder |

Download: https://wwwn.cdc.gov/nchs/nhanes/ (XPT files; `pandas.read_sas`). Put the raw files in `data/raw/` (git-ignored).

**Lp(a) is not in recent NHANES**, so it is excluded from the tree. Say this explicitly in the results.

## Label options (decide by 11:30)

| Option | Label | Pros | Cons |
|---|---|---|---|
| **A. Outcome (recommended)** | Self-reported ASCVD (MCQ160C/E/F), or linked mortality CVD death | A real "data-driven vs guideline" comparison | Cross-sectional; treated patients have *lower* LDL (reverse causation), which makes for an interesting disagreement story |
| B. Rule distillation | The rule engine's own flags | Agreement is easy to measure | Mostly circular; it only tests whether a tree can learn thresholds |

Do **A** as the main result and, if there's time, **B** as a sanity check.

## Tasks

- [ ] **(by 11:30)** Confirm the cycle, variables, and N after merging the fasting subsample. Post the numbers in the team chat.
- [ ] **(by 1:00)** Write `prepare_nhanes.py`: merge on `SEQN`, standardize column names to the biomarker enum in `schemas/`, drop or flag missing values, and save `data/processed/nhanes_cv.parquet`.
- [ ] **(by 2:30)** Write `train_tree.py`: shallow tree (`max_depth` 3–4), class-balanced, stratified split. Save the model with `joblib`, export the tree's rules as text, and save an image of the tree.
- [ ] **(by 2:30)** Write `predict.py`, a function `predict(panel) -> {flag, prob, path}` that the backend imports to fill `tree_agrees`.
- [ ] **(by 4:30)** Write `compare_rules_vs_tree.py`: run the rule engine on the held-out NHANES data and report Cohen's κ, a confusion matrix, and the disagreements binned by biomarker range (borderline vs extreme).
- [ ] **(by 5:30)** Write `score_gold_set.py`: action-set precision/recall/F1, retest-interval exact match, and top-priority match. Write the results to `results/`.
- [ ] Make one figure for the demo: tree splits overlaid on guideline thresholds (e.g., tree LDL split = 162 vs guideline 190).

## Definition of done

`results/summary.md` contains the gold-set F1, the κ, the top 3 disagreement patterns, and one figure.
