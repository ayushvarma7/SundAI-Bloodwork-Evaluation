# Progress: Temporal Health Profile, Part 1

Last updated 2026-11-29. Environment: Python 3.11 in a project-local `.venv` (uv), FalkorDB in Docker
(`docker compose up -d`, port 6390, named volume), `graphiti-core 0.32.1`, local `bge-small-en-v1.5`
embeddings. **No `ANTHROPIC_API_KEY` was available during the build**, so every LLM-path test is skipped
(not faked) and the matching eval metrics report NOT RUN.

Test run (`pytest -m "not slow"`): **83 passed, 22 skipped**. All 22 skips need the API key.
By marker: unit 47 passed · graph 33 passed / 19 skipped · spike 3 passed / 3 skipped · llm 22 skipped.

| Phase | Status | Tests | Notes |
|---|---|---|---|
| P0 spike | done, partly | S3 S4 S6 pass; S1 S2 S5 skipped (LLM) | ADR-001 answers all four questions; S1/S2/S5 to fill in with a key |
| P1 contracts | done | C1–C7 pass | `Fact.version` and `Fact.attributes` added (ADR-005) |
| P2 raw store | done | R1–R5 pass | Triggers block UPDATE/DELETE; FTS5 with porter stemming; doc_id scope (ADR-003) |
| P3 registry | done | G1–G9 pass | 12 golden LOINC codes and the HPO ids verified against NLM Clinical Tables |
| P4 units + time | done | U1–U5, T1–T3 pass | |
| P5 NHANES ingest | done | N1–N8 pass, N9 baseline below | Own CDC builder (ADR-006); windows follow the codebook wording |
| P6 views | done | V1–V7 pass | |
| P7 reconcile | done | K1–K5 pass | Order invariance holds by recomputing chains; conflicts logged and repaired |
| P8 notes ingest | built; **LLM acceptance pending** | E1–E9 skipped; post-processing unit tests pass | Design B only (ADR-002) |
| P9 dynamic schema | built; LLM parts pending | D2 (synonyms), D5, D6, D7 and D1/D4 mechanics pass; D1–D4 LLM skipped | Lexical dedupe rules (ADR-007) |
| P10 backfill | built; LLM acceptance pending | B1–B6 skipped; mechanics test with a keyword test double passes | |
| P11 Part 2 API | done (A6 LLM pending) | A1–A5, A7, A8 pass; A6 mechanics pass; A6 LLM skipped | |
| P12 demo UI | done | UI1, UI2 pass (AppTest); server smoke-tested | Demo script `scripts/demo.py` ran twice from a fresh DB: 7 pass, 1 blocked (step 5b needs the LLM) |
| P13 eval | done; exits nonzero until LLM metrics run | F1–F10 pass | `python eval/run_eval.py`: 7 of 11 metrics PASS, 4 LLM rows NOT RUN |

## What is needed to finish

1. Put `ANTHROPIC_API_KEY=…` in `.env`.
2. `pytest -m "llm or spike"` records the LLM cache under `tests/fixtures/llm_cache/`. Read any E1/E7 shortfalls
   before changing anything. Never weaken a test to pass (section 0).
3. `pytest -m slow` runs E7 (three uncached runs) and N9.
4. `python eval/run_eval.py` must exit zero.
5. A human reviews each `tests/fixtures/synthetic_patients/*/expected_facts.yaml` once (section 7.4).
6. Fill in S1/S2/S5 in ADR-001.

## Open decisions for the human (section 9)

1. **Approval policy in the demo:** implemented both. Part 2 requests auto-activate if not near-duplicates.
   Extractor proposals become *provisional* (usable at once, flagged). Near-duplicates and over-cap proposals go
   to the review queue, which has Approve, Approve-as-alias and Reject buttons in the UI; approving runs
   backfill.
2. **Embedding provider:** local fastembed `BAAI/bge-small-en-v1.5` (ADR-001). Swap in `config.yaml`.
3. **Optional sources (Synthea, NAMCS):** not added. The F8 rule (Synthea is synthetic and excluded from
   reasoning metrics) is enforced and audited.

## Baselines
- N9 baseline (2026-11-29): ingested 1000 NHANES adults (25993 facts) in 27.7 s (36.1 rows/s).
- Eval NHANES round-trip: 100.00% of 6,220 values, 200 adults in 7.4 s; firewall withheld 2,754/2,754 facts per mask
  with 0 leaks.
