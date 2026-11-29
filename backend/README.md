# backend/: Rule engine, planner, API

**Owner:** CS 1 · **Suggested stack:** Python 3.11, FastAPI, pydantic

## Components

| Module | Responsibility |
|---|---|
| `app/normalize.py` | Validate a `Panel` and convert units to canonical ones (mg/dL, %, mg/L). Reject impossible values. Never convert Lp(a) between mg/dL and nmol/L |
| `app/rules.py` | Load `rules/rule_table.csv`, evaluate the operators and conditions, and return `Finding[]` |
| `app/planner.py` | Turn findings into ranked, dated `Action[]` (ranking rules in the root README §5.3); merge duplicate retests |
| `app/evidence.py` | Serve `evidence/cache/evidence.json` by `rule_id` |
| `app/tree.py` | Import `ml/predict.py` and set `tree_agrees` on each finding |
| `app/main.py` | FastAPI routes (see below) |
| `tests/` | One test per rule at the threshold, one just below it, and one per unit conversion |

## API

```
POST /analyze            Panel → Plan
GET  /rules              list of rules
GET  /rules/{rule_id}    rule + evidence
GET  /patients/demo      demo panels from demo/patients/
GET  /health
```

The JSON shapes are in `../schemas/`.

## Tasks

- [ ] **(by 1:00)** `/analyze` returns findings from the draft CSV. Use a hard-coded mock planner if needed.
- [ ] **(by 2:30)** Planner ranking and dating, evidence endpoint, CORS enabled for the frontend.
- [ ] **(by 4:30)** Tree integration; every gold-set case runs without errors.
- [ ] Stretch: `POST /grade`, which takes an external follow-up plan (clinician or LLM) and scores it against the engine's plan for the "Graders" angle.

## Definition of done

All 3 demo patients return the correct plans, and the tests pass.
