# schemas/: Shared contracts

These schemas are frozen after 11:30 except by agreement at a sync point.

| File | Describes | Producer → Consumer |
|---|---|---|
| `panel.schema.json` | Input blood panel | Frontend / gold set / ML → Backend |
| `plan.schema.json` | Output plan (findings + ranked actions) | Backend → Frontend / ML scoring |
| `rule_table.schema.md` | Rule table columns | Bioinfo 1 → Backend / ML / Bioinfo 2 |

## Biomarker enum

`ldl_c`, `hdl_c`, `triglycerides`, `total_cholesterol`, `apob`, `lpa`, `hs_crp`, `hba1c`, `fasting_glucose`

## Priority enum

`urgent`, `high`, `moderate`, `routine`
