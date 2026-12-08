# Blood2Action: Temporal Health Profile, Part 1 (data accumulation)

Turns raw health documents (NHANES lab panels, clinic notes, lab reports, patient answers, device exports) into a
**bitemporal** patient profile on Graphiti + FalkorDB. Every fact records when it was true for the patient
(valid time) and when the system believed it (system time). Nothing is overwritten, every fact has provenance,
and the schema grows under governance.
Part 2 (the call-to-action reasoner, [`designdoc2.md`](designdoc2.md)) lives in `src/act/` and reaches Part 1
only through `src/accum/part2_api.py`. See "Part 2" below.

The design is in [`designdoc.md`](designdoc.md). Status per phase: [`docs/progress.md`](docs/progress.md).
Decisions: [`docs/adr/`](docs/adr).

## Quick start (isolated environment)

```bash
docker compose up -d                      # FalkorDB on localhost:6390, named volume (data survives restarts)
uv venv .venv --python 3.11 && uv pip install --python .venv/bin/python -e ".[dev,router]"   # router: LiteLLM for free/local models
cp .env.example .env                      # add ANTHROPIC_API_KEY for the LLM path (notes, backfill)
.venv/bin/python scripts/build_nhanes_2017_2020.py --download   # public CDC data -> data/nhanes_2017_2020_adults.csv
.venv/bin/python scripts/split_nhanes.py --check   # fixed train/valid/test split (ADR P2-014); evals use test only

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

Synthetic patients only (SYN-001…007) plus public-domain NHANES. No real patient data.

## Model profiles: Claude, or free models for testing

Which models answer is a profile in `config/models.yaml`, picked by `A2A_LLM_PROFILE` (default `claude`):

| Profile | Models | Cost | Needs |
|---|---|---|---|
| `claude` | Haiku 5.5 / Sonnet 5.5 / Opus 5.5 through the Anthropic SDK | paid | `ANTHROPIC_API_KEY` |
| `local` | `gemma3:4b` on Ollama through LiteLLM | free, offline | `ollama pull gemma3:4b` |
| `groq` | Groq free tier: gpt-oss-20b / gpt-oss-120b / qwen3.8-27b, one call at a time, paced under 8k tokens/min | free | `GROQ_API_KEY` |
| `colab` | `gemma4:12b` (fallback `gemma3:12b`) on a free Colab T4 through LiteLLM | free | run `scripts/colab_ollama_cell.py` in Colab, put the printed `OLLAMA_API_BASE` in `.env` |
| `gemini` | Gemini free tier only (no local model, nothing runs on this machine) | free | `GEMINI_API_KEY` |
| `free` | Groq / Gemini free tiers, falling back to local Ollama | free | `GROQ_API_KEY`, `GEMINI_API_KEY` |

```bash
A2A_LLM_PROFILE=local .venv/bin/python -m pytest -m llm            # LLM tests on local models
.venv/bin/python -m pytest -m local_llm -s                          # one live Ollama smoke test
```

Free-model answers are cached under `var/llm_cache/` (gitignored), apart from the committed Claude cache. They
test the plumbing; clinical quality needs the `claude` profile. Unit tests always run on the default profile.

On a free tier, one Part 2 eval is 77 pipeline runs, 64 of them single-doctor variants that only feed the "panel vs
best single doctor" row. Add `--no-single` to run 13 instead:
`A2A_LLM_PROFILE=groq .venv/bin/python eval/part2/run_eval.py --model real --no-single`.

Model log: `scripts/show_reasoning.py --profile groq --case SYN-006 --step doctor` prints each live answer with the
model's reasoning, when the provider returns it (Groq gpt-oss does; qwen does not). `--summary` gives calls and tokens
per step and model. Per run, the same reasoning is in `runs.sqlite` (`calls.reasoning`) and in the app under Run trail
→ Prompt viewer.

Retraction check: `scripts/retraction_impact.py [--person SYN-001] [--json]` lists every recommendation and
hypothesis that cites a fact retracted since its run ("entered in error", or a corrected wrong value), with the
clinician's decision about each, worst first (approved, then unreviewed, then declined). It exits 1 when anything
approved cites a retracted fact. The Review page shows the same as a red banner and a note on each affected item.
Read-only: it follows the ids already stored (plan citations, review decisions, written-back facts).

## Part 2: call to action

```
trigger -> snapshot -> rules adapter (real rules track, consume only) -> urgent alerts
        -> LLM track: triage (data only) -> quick pass | isolated doctors -> digest -> panel adjudicator
                      -> verify / patch / critic
        -> consolidate (code) -> final adjudicator loop -> run record -> write-back (feedback channels)
```

```bash
.venv/bin/python -m pytest tests/part2 -m "not slow"       # every P2 acceptance test, scripted fake model
.venv/bin/python eval/part2/run_eval.py                     # writes eval/part2/report.md (+ baselines.json)
.venv/bin/python scripts/demo_part2.py                      # section 14 demo, headless, fresh FalkorDB namespace
.venv/bin/streamlit run app/streamlit_app.py                # pages: review, run_trail, registries
```

| Module | Role |
|---|---|
| `src/act/pipeline.py` | One run end to end; pass 0 stored permanently before the loop |
| `src/act/rules_track_shim.py` | Binds Part 2 to `../backend/app/guideline` + `../rules` without modifying them (ADR P2-001) |
| `src/act/rules_adapter/` | Variables from the snapshot, the rules team's engine, urgent alerts |
| `src/act/llm_track/` | Triage, seats, case card and lens blocks, doctors, digest, panel adjudicator, verify/critic/patch, quick pass (`track.py` ties them) |
| `src/act/consolidate/`, `src/act/final_loop/` | Where the two tracks meet; routes `reask_panel` / `request_data` / `flag_rule` / `show_both` |
| `src/act/review/`, `app/pages/` | Delivery policy, review decisions, clinician UI |
| `src/act/feedback/` | Write-back, needs -> Part 1 registry, vocabulary registry, rule candidates, card feedback, stats |
| `src/act/run/scans.py` | Post-run isolation, track-boundary and sensitive-term scans |
| `src/act/llm/fake.py`, `tests/fixtures/part2/fake_llm_scripts/` | Scripted fake model (test doubles: mechanics, not clinical quality) |

Status, baselines and open decisions: [`docs/progress.md`](docs/progress.md). Decisions: `docs/adr/P2-*.md`.
