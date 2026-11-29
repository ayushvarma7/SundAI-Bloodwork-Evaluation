# contracts/: the frozen interface between backend and frontend

Two developers build the platform in parallel:

| Developer | Owns (may edit) | Must never edit | Plan to execute |
|---|---|---|---|
| **Dev A: Backend** | `backend/**` | `frontend/**`, `contracts/**`, root files | [`backend/PLAN.md`](../backend/PLAN.md) |
| **Dev B: Frontend** | `frontend/**` | `backend/**`, `contracts/**`, root files | [`frontend/PLAN.md`](../frontend/PLAN.md) |

This folder is the **only** thing they share. Because the edit sets never overlap, the two branches can never conflict.

The data team (3 people) sends **any JSON** describing patients. We don't control its shape. `POST /api/cases` adapts whatever arrives into a `PatientCase` (see "Ingesting the data team's JSON" below).

## Files

| File | What it is |
|---|---|
| `openapi.yaml` | Every endpoint and every JSON shape. **Source of truth.** |
| `examples/*.json` | One valid example per response/request. The frontend uses these as mocks; the backend uses them in contract tests |
| `validate_examples.py` | Checks that every example matches `openapi.yaml`. Run: `uv run --with pyyaml --with jsonschema python contracts/validate_examples.py` → must print `ALL OK` |

| Example file | Schema | Endpoint |
|---|---|---|
| `health.json` | `Health` | `GET /api/health` |
| `documents.json` | `DocumentSummary[]` | `GET /api/corpus/documents` |
| `chunk.json` | `Chunk` | `GET /api/corpus/chunks/{chunk_id}` |
| `search_request.json` / `search_hits.json` | `SearchRequest` / `SearchHit[]` | `POST /api/corpus/search` |
| `case_input_canonical.json` | (any JSON) | body for `POST /api/cases` in our preferred shape |
| `case_input_freeform.json` | (any JSON) | body for `POST /api/cases` in NHANES-style columns |
| `ingest_response.json` | `IngestResponse` | `POST /api/cases` |
| `cases.json` / `case.json` | `CaseSummary[]` / `PatientCase` | `GET /api/cases`, `GET /api/cases/{id}` |
| `analysis.json` | `Analysis` | `POST /api/cases/{id}/analyze`, `GET /api/cases/{id}/analysis` |
| `doctors.json` | `Doctor[]` | `GET /api/doctors` |
| `evaluation_request.json` | `EvaluationRequest` | body for `POST /api/evaluations` |
| `evaluation_started.json` | `EvaluationRunSummary` | `POST /api/evaluations` (202) |
| `evaluations.json` | `EvaluationRunSummary[]` | `GET /api/evaluations` |
| `evaluation_running.json` / `evaluation_done.json` | `EvaluationRun` | `GET /api/evaluations/{run_id}` while running / when done |

## Changing the contract

1. Avoid changing it. Most needs can be met by adding an optional field on your own side.
2. If you must change it, both developers agree in chat first. One person opens a PR titled `contract: <change>` that touches **only** `contracts/**`. In that PR:
   - bump `info.version` in `openapi.yaml`
   - update the affected `examples/*.json`
   - run `validate_examples.py`, which must print `ALL OK`
3. After it merges, each developer updates their own side in their own PR.

## Shared vocabularies (both sides hard-code these exact strings)

### Canonical lab names (`Lab.name`)

The backend maps input keys to these names, matching case-insensitively after stripping spaces, `-` and `_`. Unknown names become labs (`name = slug(raw_name)`) **only** when they sit inside an explicit labs container (`labs`, `results`, `biomarkers`, `tests`, `panel`). Unknown top-level keys go to `extra`.

| Canonical | Unit | Aliases the backend must recognise |
|---|---|---|
| `hba1c` | % | hba1c, a1c, hemoglobin_a1c, glycohemoglobin, glycated_hemoglobin, hba1c_pct, lbxgh |
| `fasting_glucose` | mg/dL | fasting_glucose, fpg, glucose_fasting, glucose_fasting_mg_dl, fasting_plasma_glucose, lbxglu |
| `random_glucose` | mg/dL | glucose, random_glucose, glucose_serum_mg_dl, lbxsgl |
| `ldl_c` | mg/dL | ldl, ldl_c, ldl_cholesterol, ldl_friedewald_mg_dl, ldl_nih_mg_dl, lbdldl |
| `hdl_c` | mg/dL | hdl, hdl_c, hdl_cholesterol, hdl_mg_dl, lbdhdd |
| `triglycerides` | mg/dL | tg, triglycerides, triglycerides_mg_dl, lbxtr |
| `total_cholesterol` | mg/dL | tc, total_cholesterol, total_chol_mg_dl, cholesterol, lbxtc |
| `uacr` | mg/g | uacr, acr, albumin_creatinine_ratio, urine_alb_creat_mg_g, urdact |
| `creatinine` | mg/dL | creatinine, serum_creatinine, creatinine_mg_dl, lbxscr |
| `egfr` | mL/min/1.73m² | egfr (if absent, the backend computes it from creatinine + age + sex with CKD-EPI 2021) |
| `fasting_insulin` | µU/mL | insulin, fasting_insulin, insulin_uu_ml, lbxin |
| `hs_crp` | mg/L | crp, hscrp, hs_crp, hscrp_mg_l, lbxhscrp |
| `alt` / `ast` | U/L | alt, alt_u_l, lbxsatsi / ast, ast_u_l, lbxsassi |
| `hemoglobin` | g/dL | hemoglobin, hgb, hemoglobin_g_dl, lbxhgb |

Unit conversion: if glucose is given in mmol/L, or the value is < 35 for a glucose key, multiply by 18.016. If HbA1c is given in mmol/mol, or the value is > 20, convert: % = mmol/mol × 0.0915 + 2.15.

### Patient field aliases (`Patient`)

| Field | Aliases | Value mapping |
|---|---|---|
| `age` | age, age_years, ridageyr | number |
| `sex` | sex, gender, riagendr | `1`/`male`/`m` → `M`, `2`/`female`/`f` → `F`, else `unknown` |
| `race_ethnicity` | race, ethnicity, race_ethnicity, race_eth, ridreth3 | string; NHANES `6` → `"nh_asian"` |
| `bmi` | bmi, bmxbmi | number |
| `waist_cm` | waist, waist_cm, bmxwaist | number |
| `sbp` / `dbp` | sbp, systolic, bpxosy1..3 / dbp, diastolic, bpxodi1..3 | mean of all matches |
| `smoker` | smoker, smoking, smoking_status | never / former / current / unknown |
| `has_diabetes` | has_diabetes, diabetes, told_diabetes, diq010 | `1`/`true`/`yes` → true, `0`/`2`/`false`/`no` → false |
| `pregnant` | pregnant, ridexprg | `1`/true → true |
| `medications` | medications, meds, rx_drugs | a string is split on `;` or `,` |

Case-level fields: `case_id` (aliases: id, case_id, patient_id, seqn; generated if missing), `panel_date` (date, panel_date, collected_at), `notes`, and `expected_actions` (passed through if it already matches the `ExpectedAction` schema). **Everything else goes into `extra`.**

### Actions

- `ActionType` (enum): `REPEAT_TEST`, `ORDER_TEST`, `LIFESTYLE`, `MEDICATION_REVIEW`, `REFERRAL`, `MONITOR`, `URGENT_CARE`, `NO_ACTION`.
- `Target` (enum): the list in `openapi.yaml`. Use `other` + `target_detail` when nothing fits.
- **Action key** = `f"{action_type}:{target}"`, e.g. `REPEAT_TEST:hba1c`. All agreement metrics compare these keys.
- `Priority`: `urgent` > `high` > `moderate` > `routine`.

### The 5 doctors (`doctor_id`)

`d1_guideline`, `d2_busy_pcp`, `d3_proactive`, `d4_conservative`, `d5_patient_centered`. Names, colors and descriptions are in `examples/doctors.json`. The backend serves exactly that list. The prompts live in `backend/prompts/doctors/`.

## Metric definitions (backend computes them; frontend only displays them)

All metrics are computed per case, then averaged over cases in the report.

| Metric | Definition |
|---|---|
| `pairwise_jaccard[a][b]` | \|keys(a) ∩ keys(b)\| / \|keys(a) ∪ keys(b)\|; 1.0 if both are empty |
| `fleiss_kappa` | Items = union of action keys across the doctors for this case; each doctor rates each item 1 (included) or 0. Standard Fleiss' κ with 2 categories. `null` if fewer than 2 items |
| `f1_vs_reference[d]` | F1 between doctor d's keys and the reference analysis's keys |
| `f1_vs_expected[d]` | Same, against `PatientCase.expected_actions`; `null` if the case has none |
| `timeframe_spread_days` | For each key chosen by ≥ 2 doctors with a non-null `timeframe_days`: max − min. Then the median over keys. `null` if no such key |
| `top_priority_agreement` | Fraction of doctors whose rank-1 key equals the reference's rank-1 key |
| `citation_coverage` | Actions with ≥ 1 citation / all actions |
| `citation_validity` | Citations with `valid == true` / all citations. A citation is valid if its `chunk_id` is in the evidence pack **and** the normalized quote is a substring of the normalized chunk text, or a fuzzy match with `rapidfuzz.fuzz.partial_ratio ≥ 90`. Normalization: lowercase, unify unicode dashes and ≥/≤ to ascii, collapse whitespace |
| `diagnostic_language_hits` | Regex hits in `patient_message` + action descriptions: `\byou (have\|are diagnosed with\|suffer from)\b`, `\bdiagnos(is\|ed) of (diabetes\|prediabetes\|ckd)\b` |
| Judge scores | 1–5 per criterion from the blinded judge (plans shown as Plan A–E in shuffled order, seeded by case_id) |

**Composite score (leaderboard)** = mean of four 0..1 numbers:
- `judge_overall / 5` (if the judge is off, this term is dropped and the mean is over three numbers)
- `f1_vs_reference`
- `citation_validity`
- `1 − min(1, diagnostic_language_hits / n_cases)`

**Most contested actions:** for each key, the inclusion rate = fraction of doctors that included it in a case. The list is sorted by |mean_inclusion_rate − 0.5| ascending, top 10.

## Integration checkpoints

| # | When | Check |
|---|---|---|
| C1 | Backend milestone B3 done | `curl localhost:8000/api/health` matches `health.json` shape. Frontend sets `VITE_USE_MOCKS=false` and the Home page loads |
| C2 | B5 done | Upload `examples/case_input_freeform.json` from the frontend Cases page; it appears in the list |
| C3 | B7 done | "Analyze" on a case returns a plan; citations open the PDF at the right page |
| C4 | B9 done | A full evaluation run on 2 cases shows the leaderboard and heatmap |
