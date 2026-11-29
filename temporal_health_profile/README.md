# Blood2Action: Temporal Health Profile, Part 1 (data accumulation)

Turns raw health documents (NHANES lab panels, clinic notes, lab reports, patient answers, device exports) into a
**bitemporal** patient profile on Graphiti + FalkorDB. Every fact records when it was true for the patient
(valid time) and when the system believed it (system time). Nothing is overwritten, every fact has provenance,
and the schema grows under governance.
Part 2 (the call-to-action reasoner) plugs into `src/accum/part2_api.py`.

The design is in [`designdoc.md`](designdoc.md). Status per phase: [`docs/progress.md`](docs/progress.md).
Decisions: [`docs/adr/`](docs/adr).

## Quick start (isolated environment)

```bash
docker compose up -d                      # FalkorDB on localhost:6390, named volume (data survives restarts)
uv venv .venv --python 3.11 && uv pip install --python .venv/bin/python -e ".[dev]"
cp .env.example .env                      # add ANTHROPIC_API_KEY for the LLM path (notes, backfill)
.venv/bin/python scripts/build_nhanes_2017_2020.py --download   # public CDC data -> data/nhanes_2017_2020_adults.csv

.venv/bin/python -m pytest -m "not slow"  # unit + graph (+ llm/spike when a key or cached responses exist)
.venv/bin/python eval/run_eval.py         # writes eval/report.md; nonzero exit if any metric fails or cannot run
.venv/bin/python scripts/demo.py          # section 10 demo, headless, from a fresh database
.venv/bin/streamlit run app/streamlit_app.py
```

Everything Python lives in `.venv`. FalkorDB runs in its own container (`blood2action-falkordb`).

## How it fits together

```
raw document ──► RawStore (SQLite, content-addressed, immutable, FTS5)
                   │
        structured? ├── yes ─► NhanesMapper (mapping YAML, no LLM)
                   └── no  ─► NotesExtractor (one structured-output call; schema = live registry)
                                 └─ unmapped ─► grounding ─► provisional concept / review queue
                   ▼
  units + time normalization ─► label firewall (eval masks) ─► Reconciler (rules by kind)
                   ▼
  FalkorDB: one graph per patient (Graphiti group), RELATES_TO edge per fact *version*
                   ▼
  Outbox events ─► Part 2      Views: current / as_of / as_known_at / timeline / diff / evidence_view
```

| Module | Role |
|---|---|
| `models.py`, `ids.py`, `factory.py` | Contracts (section 5) and deterministic ids |
| `rawstore.py` | Immutable raw documents (no update or delete; triggers enforce it) |
| `registry/` | Versioned concepts: ADD / EXTEND / SPLIT / MERGE / DEPRECATE / PROMOTE, dedupe, policy, Pydantic generation |
| `units.py`, `timeparse.py` | Unit conversion to canonical UCUM; time expressions with honest precision |
| `ingest/structured/nhanes.py` | NHANES 2017–2020 mapper (lossless round trip) |
| `ingest/unstructured/notes.py`, `grounding.py` | LLM extraction (design B) and grounding |
| `reconcile.py`, `views.py`, `factstore/` | Temporal rules, bitemporal views, graph store |
| `backfill.py` | Re-read old documents when a concept goes live |
| `firewall.py`, `audit.py` | Label firewall, eval store, bias audit F4–F10 |
| `part2_api.py`, `events.py`, `search.py` | Part 2 contract, outbox, Graphiti semantic search |

## Without an API key

The deterministic system (NHANES ingest, registry, reconciliation, views, firewall, Part 2 API, UI) is fully
tested. The LLM path (note extraction, backfill, the question/answer loop) is built, and its tests skip until
`ANTHROPIC_API_KEY` is set. The first run records responses to `tests/fixtures/llm_cache/` and later runs replay
offline. Mechanics tests check the code around the LLM with fixed structured outputs or a labelled keyword test
double; none of them feed a quality metric.

Synthetic patients only (SYN-001…005) plus public-domain NHANES. No real patient data.
