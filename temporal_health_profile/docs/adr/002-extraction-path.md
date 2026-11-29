# ADR-002: Note extraction path, design B (own structured extraction)

Status: accepted · 2026-11-29 · Phase 8

## Context

Section 6 Phase 8 offers A (Graphiti `add_episode` + post-pass) and B (one structured-output LLM call per note
with a schema generated from the live registry), and allows building B only when time is short.

## Decision

Build **B only** (`src/accum/ingest/unstructured/notes.py`). The A-versus-B bake-off was not run.

Why B:
* Assertion, subject/relation, evidence quote and verbatim time expressions are explicit output fields, which
  is what E2 (negation), E3 (family history), E4 (time) and E9 (spans) test. In A they would have to be
  recovered in a post-pass from free-form edge facts.
* A lets Graphiti's LLM merge entities and invalidate edges. Phase 7 makes our rules the authority, and
  risk 3 in section 9 (entity resolution merging "vitamin D level" with "vitamin D3 supplement") goes away when
  we ground to registry ids ourselves.
* A runs several LLM prompts per episode, which costs more and is harder to cache.
* The S1/S2 spikes that A depends on could not run without an API key.

How B works:
* The JSON schema enumerates live concept ids (active and provisional). A concept activated by
  `request_fields` is extractable on the next call with no code change (D3).
* The model's output is post-processed deterministically: grounding (`grounding.py`: exact/alias → ontology code →
  embedding ≥ 0.90 with a 0.03 margin, because LDL and HDL embed at 0.93), unit normalization, time resolution
  against the note date (`timeparse.py`), span location, and schema proposals for `unmapped` items (Phase 9).
* Corrections ("entered in error") are returned as `is_correction` and handled by the reconciler; nothing
  is inserted.
* Backfill uses a narrow single-concept call (`extract_concept`) whose prompt states that silence is not absence.
* Requests go through the record/replay cache (ADR-004).

## Consequences

E1–E9 (and D1–D4, B1–B6, A6) are real LLM-path tests. They skip without a key or a recorded cache entry. Once
a key is set, `pytest -m llm` records the cache, and re-runs are offline and deterministic.
