# Progress: Temporal Health Profile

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

---

# Part 2: Call to action (designdoc2.md)

Last updated 2026-11-29. Same isolated environment (`.venv`, FalkorDB on 6390). **No `ANTHROPIC_API_KEY`**: every
Part 2 test ran on the scripted fake model (designdoc2 10.3). The `llm`-marked real-model tests (D5, F10) are
written and skip until a key or cached responses exist.

Test run (`pytest -m "not slow"`, whole project, 2026-12-07): **350 passed, 26 skipped, 1 xfailed, 0 failed**
(the 2 extra skips are the opt-in live Ollama tests). The 24 skips
need the API key. The 1 xfail is SYN-001's scenario conflict in ADR P2-011 (left failing on purpose, not weakened).
Protected rules-track files (`../backend/app/guideline`, `../rules`) are hashed before and after the session (X4):
unchanged.

| Phase | Status | Tests |
|---|---|---|
| R1–R5 Part 1 changes | done (R3 `request_fields(wait_seconds=)` returns new fact ids) | part1_changes, r1_clinician_review |
| P2-0 discovery | done: Part 2 now runs on the **real** rules track via `src/act/rules_track_shim.py` (ADR P2-001) | X1–X4 |
| P2-1 config | done | CF1–CF5 |
| P2-2 rules adapter | done | V1–V7 |
| P2-3 context | done (card `valid_from` moved, ADR P2-009) | W1–W6 |
| P2-4 trigger, snapshot, record, budget | done | T1–T6 (+ confirm-only review) |
| P2-5 triage, seats | done (rare threshold 0.15, measured SYN-003 top 0.1875, ADR P2-005) | B1–B7 |
| P2-6 case card, prompts | done | L1–L6 |
| P2-7 doctors | done on fake; D5 real-model skipped | D1–D4 |
| P2-8 digest, adjudicator, ranking | done | G1–G6 |
| P2-9 verify, critic, patch | done | P1–P6 |
| P2-10 quick pass | done | Q1–Q3 |
| P2-11 consolidation | done | C1–C6 (property tests, 200 plans) |
| P2-12 final loop | done on fake; F10 real-model skipped | F1–F9 |
| P2-13 review UI | done (`app/pages/review.py`, `run_trail.py`, `registries.py`) | U1–U4 |
| P2-14 feedback | done | E1–E7 + units |
| Retraction check (VibeCoded PR-010) | done: `act/review/retraction_impact.py`, Review page banner, `scripts/retraction_impact.py` | test_retraction_impact (5 unit + 1 graph) |
| P2-15 eval | built; **exits 1** on one row (below) | eval unit + slow test |
| Model profiles (ADR P2-013) | done for Part 2 and Part 1 extraction: `claude` (default, native SDK), `gemini` (free tier, verified), `colab` (gemma4:12b on a free Colab GPU), `groq` (free tier, paced), `local` (Ollama via LiteLLM), `free` (Groq/Gemini → Ollama); `A2A_LLM_PROFILE` picks one. Demo on `gemini`: steps 1, 2, 3, 5 PASS; step 4 waits on an owner decision (check wording) | test_llm_router (20 unit + 1 live), test_llm_router_part1 (6 unit + 1 live) |
| NHANES split (ADR P2-014) | done: train 6,287 / valid 1,298 / test 1,380 by SEQN hash; evals read `test` only, fixtures/demos/app `train` | test_nhanes_split (8) |
| Scenarios (10.2) | 7 of 8 meet every expectation; SYN-001 misses one (ADR P2-011, deferred by the owner). SYN-002 fixed by PR-012 (family-history triage signal, family-aware card matching, USPSTF BRCA card) | test_p2_scenarios, test_family_history (15) |

Bugs found and fixed while building the tests (each guarded by a test): re-ask template crashed on literal JSON
braces; the final adjudicator prompt leaked which position was the rule (conflict id); a pass that cut a child
snapshot counted as "no change"; a double re-run could drop the panel position; triage sent rare clusters to the
quick pass; HbA1c drift was measured on mmol/mol (affine unit, false RCV trend); questions to the person were not
free in test ranking; snapshot ids hashed a random per-ingestion run id (cache could never replay); review
rule-outs and confirms triggered runs; uncited wellness statements passed verification; a patched item kept the
person-facing text of its old action, so a blocked referral still read "suggests seeing a specialist" (PR-013).

## Eval (`eval/part2/run_eval.py --model fake --nhanes-n 200`, NHANES test split since ADR P2-014)

Every zero-tolerance row is 0 (isolation, track boundary, race/ethnicity, missing or changed rule items, unsafe
items, uncited claims, self-triggers, must-not violations). Panel 0.750 ≥ best single doctor 0.625; merged 0.750 ≥
rules-only 0.125 and panel-only 0.625. Since PR-012 (2026-12-07) the eval **passes overall**: scenario
must-include recall 0.929 (13/14), panel 0.875 ≥ best single doctor 0.625, merged 0.875. The one miss is SYN-001 (ADR
P2-011, deferred by the owner). Fake-model numbers measure mechanics, not clinical quality.

## Baselines (fake model; `eval/part2/baselines.json`)
- Tokens per run (estimated by the fake, chars/4): quick 542 (n=203), small 4,418 (n=4), full 5,732 (n=1).
- Loop passes: mean 1.00, max 2.
- Wellness false-alarm rate: 0.0% of 28 clean NHANES adults (structural on the fake model; NHANES has no reference
  ranges, so every NHANES run triages quick, ADR P2-012).

## Demo (`scripts/demo_part2.py`, fresh FalkorDB namespace, fake model)
Ran twice from a fresh database: steps 1–6 PASS both times (urgent alert before any LLM call; SYN-007 ALT rule kept
verbatim and flagged; isolation scans zero; SYN-003 rule-out not re-raised without new evidence; SYN-006 wellness
with the ferritin trend; field activation + backfill and a candidate rule passing the rules team's checker).
Step 7 now PASSes too (2026-12-07, after PR-012): all 7 steps pass on the fake model. ~22 s per run.

## What is needed to finish Part 2
1. **ADR P2-011, SYN-001** (expects a pathway-A rule for a diagnosed person): **deferred** by the owner
   (2026-12-07: nothing rules-related changes for now). SYN-002 was decided and fixed by PR-012; the eval and demo
   exit 0 with SYN-001 as the one counted miss.
2. Put `ANTHROPIC_API_KEY` in `.env`, review the scenario expectations, then `pytest -m llm` (records
   `tests/fixtures/llm_cache/part2/`) and `eval/part2/run_eval.py --model real`. Run SYN-003 three times uncached for
   the stability check (10.4).
3. Rules team: ADR P2-001. The 12 of 30 real rules that can't fire (unmapped composite variables such as
   `prediabetes`, `risk_factor`, `on_statin`) are **deferred** by the owner (2026-12-07), and so is the `*` wildcard
   question (2026-12-08, ADR P2-002). The other questions to the rules team (ADR P2-001 section 4) are still open.
4. ADR P2-012 open items (NHANES reference ranges, cycle-precision windows); ADR P2-009 card versions.
