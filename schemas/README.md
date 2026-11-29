# schemas/: Shared contracts

These are frozen after 11:30 except by agreement at a sync point.

| File | Describes | Producer → Consumer |
|---|---|---|
| `panel.schema.json` | Input panel + patient context | Frontend / gold set / ML → Backend |
| `plan.schema.json` | Output plan (findings + ranked actions) | Backend → Frontend / ML scoring |
| `grade.schema.json` | LLM extraction (`$defs/extraction`) + `/grade` response | Backend grader → Frontend / E5 |
| `rule_table.schema.md` | Rule table columns + `trigger_expr` grammar | Bioinfo 1 → Backend / ML / Bioinfo 2 |

## Biomarker enum

Panel `labs` keys: `hba1c`, `fasting_glucose`, `ldl_c`, `hdl_c`, `triglycerides`, `total_cholesterol`, `uacr`, `creatinine`, `fasting_insulin` (all optional)
Derived by the backend: `egfr` (CKD-EPI 2021, race-free), `sbp`, `dbp` (means)

## Priority enum

`urgent`, `high`, `moderate`, `routine`
