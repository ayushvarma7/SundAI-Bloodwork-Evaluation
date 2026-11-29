# backend/: FastAPI + RAG + doctor-panel evaluation

**Owner:** Dev A · **Build instructions:** [`PLAN.md`](PLAN.md), executed top to bottom · **Interface:** [`../contracts/openapi.yaml`](../contracts/openapi.yaml)

What it does:
1. Indexes the research-paper PDFs in `corpus/papers/` (from the evidence teammate; metadata in `corpus/manifest.json`) with BM25.
2. Accepts any patient JSON from the data team and normalizes it into `PatientCase`.
3. **RAG analysis:** retrieves evidence for the patient's labs, then Claude writes a ranked, dated follow-up plan where every action cites a verbatim quote from a paper.
4. **Doctor panel:** five prompt-defined doctor styles (`prompts/doctors/`) write plans from the same evidence. A blinded judge scores them, an adjudicator writes a consensus plan, and agreement metrics quantify how much "doctors" disagree.

Run it from the repo root: `make setup && make dev`. Without an API key it runs in mock mode.

## Status (2026-11-29)

B0–B10 implemented on branch `backend/main`. `uv run pytest -q` → 30 passed (mock mode, offline).

```bash
cd backend
uv run python -m app.corpus.build_index          # after adding PDFs to corpus/papers/
uv run uvicorn app.main:app --reload --port 8000 # API docs at /docs
```
