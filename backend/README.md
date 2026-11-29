# backend/: Normalizer, rule engine, planner, API

**Owner:** CS 1 · **Suggested stack:** Python 3.11, FastAPI, pydantic

## Components

| Module | Responsibility |
|---|---|
| `app/normalize.py` | Validate the `Panel`; convert units (glucose mmol/L × 18.016 → mg/dL); compute `egfr` (CKD-EPI 2021, race-free), `sbp_mean`/`dbp_mean`, optional `homa_ir`; pick the pathway A or B from `has_diabetes`; drop FPG rules if `fasting = false`; refuse pregnant or under-18 patients with a clear out-of-scope message |
| `app/rules.py` | Load `rules/rule_table.csv`; evaluate single-marker rules; dedicated functions for the composite rules (`DM_RANGE_BOTH`, `DM_DISCORDANT`, `METSYN`) |
| `app/screening.py` | ADA vs USPSTF screening-eligibility verdicts for `/compare` |
| `app/planner.py` | Findings → ranked, dated actions (README §7); merge duplicate retests, keeping the earliest date |
| `app/evidence.py` | Serve `evidence/cache/evidence.json` |
| `app/tree.py` | Wrap `ml/predict.py` → risk + decision path |
| `app/main.py` | Routes |
| `tests/` | Each threshold at, just below, and just above its cut-off; unit conversion; composite rules |

## API

```
POST /analyze             Panel → Plan
GET  /rules               list
GET  /rules/{rule_id}     rule + evidence
GET  /patients/demo       demo panels (demo/patients/)
GET  /compare/{patient}   {ada: {eligible, reasons[]}, uspstf: {eligible, reasons[]}, tree: {risk, path}}
GET  /health
```

## Tasks

- [ ] **(by 1:00)** `/analyze` returns findings from the CSV (single-marker rules).
- [ ] **(by 2:30)** Composite rules, planner, evidence endpoint, CORS.
- [ ] **(by 4:30)** `/compare`, tree integration, all gold cases run.
- [ ] Stretch: `POST /grade`, which scores an external plan (clinician or LLM) against the engine's plan.
