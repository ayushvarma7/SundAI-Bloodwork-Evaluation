# schemas/: Shared contracts

These are frozen after 11:30 except by agreement at a sync point.

| File | Describes | Producer → Consumer |
|---|---|---|
| `panel.schema.json` | Input panel + patient context | Frontend / gold set / ML → Backend |
| `plan.schema.json` | Output plan (findings + ranked actions) | Backend → Frontend / ML scoring |
| `rule_table.schema.md` | Rule table columns | Bioinfo 1 → Backend / ML / Bioinfo 2 |

## Biomarker enum

Measured: `hba1c`, `fasting_glucose`, `ldl_c`, `hdl_c`, `triglycerides`, `total_cholesterol`, `uacr`, `creatinine`, `fasting_insulin`, `hs_crp`
Derived by the backend: `egfr` (CKD-EPI 2021), `sbp_mean`, `dbp_mean`, `homa_ir`

## Priority enum

`urgent`, `high`, `moderate`, `routine`
