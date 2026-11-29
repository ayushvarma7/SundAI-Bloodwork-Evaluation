# app/guideline: deterministic rule engine + grader

Lives beside the platform backend (`app/main.py`, RAG + doctor panel) without touching it.

| File | What it does |
|---|---|
| `rules.py` | Loads `rules/rule_table.csv`, `rules/action_vocab.csv`, `rules/screening_criteria.csv` |
| `safe_expr.py` | Whitelisted `ast` evaluator for `trigger_expr` (never `eval`) |
| `normalizer.py` | Units, BP means, CKD-EPI 2021 eGFR, composite flags, pathway A/B |
| `engine.py` | Fires rules, ranks (priority → evidence grade → exceedance), dates, merges → plan; ADA vs USPSTF |
| `grader.py` | Claude extracts a clinician plan into a fixed vocabulary (schema-validated, cached); pure-Python comparison |
| `evidence_watch.py` | New-evidence search (PubMed), ADA edition check, PubChem records; reports only, reviewer accepts papers |
| `api.py` | Standalone FastAPI app: `POST /analyze`, `POST /grade`, `GET /rules`, `/rules/{id}`, `/patients/demo`, `/compare/{patient}`, `/health`, `/evidence/{rule_id}`, `POST /evidence/check`, `/guidelines/ada` |

Mounted in the platform backend at `/api/guideline` (docs: http://localhost:8000/api/guideline/docs; through the React dev proxy: http://localhost:5173/api/guideline/...). Standalone: `cd backend && uv run uvicorn app.guideline.api:app --port 8100`
Used directly by `ml/` (eGFR, screening criteria).
Tests: `backend/tests/test_guideline_*.py` (run with the rest: `cd backend && uv run pytest`).
