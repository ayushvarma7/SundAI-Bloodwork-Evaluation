# ADR-004: LLM model, determinism and refusals

Status: accepted · 2026-11-29 · Phases 1 and 8

* **Model**: `claude-opus-5-5`, set only in `config.yaml` (`llm.model`). Effort `medium` (`llm.effort`).
* **Temperature 0 is not available.** Phase 8 asks for "temperature 0", but current Claude models reject
  `temperature`/`top_p`/`top_k` with a 400. Determinism comes from the record/replay cache instead
  (`llm_cache.py`, keyed by a hash of model + effort + system + user + schema). Tests replay offline. Test E7
  measures stability across three uncached runs (`cache_mode=off`).
* **Structured output**: `output_config.format = json_schema` with `additionalProperties: false` on every object,
  so responses always parse.
* **Refusals**: `llm.server_side_fallback: true` sends the `server-side-fallback-2026-07-01` beta with
  `fallbacks: "default"`. If the whole chain refuses, the call raises `LLMRefused`; nothing is written. Set the
  flag to false to send plain requests.
* **Credentials**: `ANTHROPIC_API_KEY` (or `ANTHROPIC_AUTH_TOKEN`) from the environment or `.env`. Without them
  and without a cache hit, calls raise `LLMUnavailable`. LLM tests skip; the eval reports NOT RUN.
* **Cache location**: `tests/fixtures/llm_cache/`. Commit it so CI replays without a key.
