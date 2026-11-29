# ADR-001: Graphiti on FalkorDB, observed behaviour and how we use it

Status: accepted (S1, S2, S5 pending an API key) · 2026-11-29 · Phase 0

Installed: `graphiti-core 0.32.1`, `falkordb 1.8.2` (client), FalkorDB server `falkordb/falkordb:latest` in
Docker with the named volume `falkordb_data`, exposed on host port 6390. Probes: `tests/test_p00_spike.py`;
raw observations: `var/spike/observations.json`.

## What we found

| Probe | Result |
|---|---|
| S1 episode invalidation | **Not run**: `add_episode` is LLM-driven and no `ANTHROPIC_API_KEY` was available. |
| S2 custom entity type | **Not run** (same reason). |
| S3 direct triple | `EntityEdge.save()` keeps `valid_at = 2024-06-02T00:00:00+00:00` exactly; `created_at` is the write time. Datetimes are stored as ISO strings (the Falkor driver converts them). Flat attributes (strings, lists of primitives) round-trip. **A nested dict attribute is rejected**: `Property values can only be of primitive types or arrays of primitive types`. `add_triplet` ran without calling the tripwire LLM in this probe, but its code path calls `resolve_extracted_edge(llm_client, …)` for dedupe and invalidation when candidate edges exist. |
| S4 group isolation | Search in `spike-a` returned only `spike-a` facts. On FalkorDB, Graphiti routes **each `group_id` to its own graph** (`handle_multiple_group_ids` clones the driver with `database=group_id`). |
| S5 re-ingestion | **Not run** (needs the LLM). Upstream guard is in place regardless (see Q3). |
| S6 restart | A marker written before `docker restart` was read back afterwards. The named volume works. |

## The four questions

1. **Temporal field names and semantics.** `valid_at` / `invalid_at` (valid time), `created_at` / `expired_at`
   (system time) on `RELATES_TO` edges, ISO-8601 strings. Mapping used: `valid_from→valid_at`,
   `recorded_at→created_at`, `superseded_at→expired_at`. `invalid_at` means "stopped being true", so it is set
   only for state intervals; a point fact's uncertainty-window end is stored as `window_end` instead
   (see ADR-005).
2. **Edge attributes or side table?** Edge attributes. Scalars are flat properties (`fact_id`, `version`,
   `kind`, `assertion`, `label_role`, `subject`, …) for Cypher filtering; the full canonical `Fact` is a JSON string
   in `fact_json` because FalkorDB rejects nested maps. No SQLite side table was needed. `FactStore` hides this.
3. **Does re-ingestion duplicate?** Not measured for `add_episode` (S5 pending). It does not matter for our
   write path: we never call `add_episode`/`add_triplet` to write facts. Writes are direct Cypher `MERGE` on a
   deterministic edge uuid (`uuid5(fact_id:version)`), the raw store's content hash blocks duplicate documents,
   and the pipeline skips documents already processed by the same extractor version (tests N7, B5, A7).
4. **Embedder and LLM settings.** Embedder: local `fastembed` with `BAAI/bge-small-en-v1.5` (ONNX, 384-d, no API
   key), wrapped as a Graphiti `EmbedderClient`. Cross-encoder: a no-op reranker (Graphiti defaults to OpenAI).
   LLM: Anthropic, model name only in `config.yaml` (`claude-opus-5-5`); see ADR-004.

## Decision

* One FalkorDB graph per patient: graph name = `group_id` = `{namespace}__{patient_id}`. This is Graphiti's own
  FalkorDB convention, so `Graphiti.search(group_ids=[…])` works over our facts (`accum/search.py`), and patient
  isolation is physical (test V7).
* Nodes: `(:Entity:Patient)` and `(:Entity:Concept)`; one `RELATES_TO` edge per **fact version** with Graphiti's
  property names, plus `fact_embedding` (vecf32) for text-derived facts. Graphiti's range and fulltext indices
  are created per patient graph.
* Facts are written with deterministic Cypher, never through Graphiti's LLM-driven `add_triplet`/`add_episode`,
  so Graphiti never decides temporal semantics. Views read by direct Cypher and filter in Python. The Phase 7
  conflict check compares edge temporal fields with what the rules wrote and repairs differences (test K5).

## Follow-up when a key is available

Run `pytest -m spike` to fill in S1, S2 and S5 here. Note: Graphiti's `AnthropicClient` may send sampling
parameters that current models reject (ADR-004). That affects only design A, which we did not build (ADR-002).
