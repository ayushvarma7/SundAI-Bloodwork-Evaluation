# Rule table schema (`rules/rule_table.csv`)

One row per rule. The engine reads this CSV at startup; editing a threshold here changes behavior without touching Python.

| Column | Required | Type | Notes |
|---|---|---|---|
| `rule_id` | yes | string | Stable, unique. Never rename after freeze |
| `pathway` | yes | `A` / `B` / `any` | A = no known diabetes, B = known diabetes |
| `trigger_expr` | yes | expression | See grammar below |
| `action_text_doctor` | yes | string | Clinician phrasing. No diagnosis language, no drug names/doses (metformin for prevention is the only exception) |
| `action_text_patient` | yes | string | Plain language |
| `priority` | yes | `urgent` / `high` / `moderate` / `routine` | |
| `retest_days` | yes | int | `due_date = panel_date + retest_days` |
| `source` | yes | string | e.g. `ADA Standards of Care 2026` |
| `section` | yes | string | e.g. `§2` |
| `evidence_grade` | no | string | ADA A/B/C/E or USPSTF grade; blank if unknown |
| `team_judgment` | yes | `true` / `false` | True when the interval or threshold is our choice, not stated in the source. See `rules/notes.md` |

## `trigger_expr` grammar

Evaluated by a whitelisted `ast` walker (`backend/app/safe_expr.py`), never `eval`.

- Literals: numbers, `true` / `false`, quoted strings.
- Comparisons: `<`, `<=`, `>`, `>=`, `==`, `!=` (chains like `5.7 <= hba1c < 6.5` allowed).
- Boolean: `and`, `or`, `not`. Arithmetic: `+ - * /`.
- Functions: `present(x)`, `missing(x)`, `count(a, b, ...)` (number of truthy args).
- Variables (all canonical units; absent labs are `null`):
  - Labs: `hba1c` (%), `fpg` (mg/dL), `ldl`, `hdl`, `tg`, `tc` (mg/dL), `uacr` (mg/g), `creatinine` (mg/dL)
  - Derived: `egfr` (CKD-EPI 2021, race-free), `sbp`, `dbp` (means, mmHg)
  - Context: `age`, `sex` (`"M"`/`"F"`), `bmi`, `waist`, `asian`, `has_diabetes`, `on_statin`, `family_hx`, `cvd_history`, `smoker`, `htn_history`
  - Composite: `prediabetes`, `glycemia_normal`, `risk_factor` (any ADA screening risk factor we model), `cv_risk_factor`

Any comparison involving a `null` value is false, so a rule never fires on a missing lab unless it uses `missing(...)`.
