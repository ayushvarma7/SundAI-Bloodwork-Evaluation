# ADR P2-013: Model profiles, and a LiteLLM router for free and local models

Status: accepted · 2026-12-05 · designdoc2 section 12 (models), P2-7 (client), Q7, Q8

**Found.** Section 12 fixes one tier map (`cheap`, `doctor`, `adjudicator` → Claude model ids) and the client
calls only the Anthropic SDK. Without a key, every `llm` test skips and `--model real` is blocked, so the pipeline
had never run on real (non-scripted) model output. The owner wants free, fast runs to get the pipeline working
end to end, and Claude for the results that count.

**Decided.**
* `config/models.yaml` gains `profile:` and `profiles:`. `A2A_LLM_PROFILE` overrides `profile:`. The default is
  `claude`. The top-level `tiers`, `effort`, `max_tokens`, `cache_dir` are unchanged and are the `claude`
  profile's values; other profiles override them.
* Two backends (`src/accum/llm_router.py`):
  * `anthropic`: the existing native SDK path in `RealLLM._call`, unchanged. It keeps `output_config.effort`,
    `cache_control` prompt caching (ADR P2-006) and structured outputs, which an OpenAI-compatible shim would not
    carry. The `claude` profile's cache keys are byte-identical to before (test
    `test_claude_cache_key_is_identical_to_the_pre_router_key`).
  * `litellm`: a LiteLLM `Router` for every other provider. A tier is an ordered list of deployments; deployment
    `i` falls back to `i+1` when a call fails. Ollama gets a default `api_base`.
* Shipped profiles: `local` (Ollama `gemma3:4b`, `num_ctx: 16384` because Ollama's default context silently cuts
  long case cards) and `free` (Groq and Gemini free tiers, Ollama last).
* Structured output: the request schema goes as `response_format: json_schema` (LiteLLM maps it to Ollama's
  `format`, which is grammar-constrained decoding). For a model without schema support, the schema is appended to
  the system prompt and the reply is parsed leniently (code fence, outermost object). Code still validates every
  response, as before.
* Credentials are per profile: `local` needs none; `free` needs the keys LiteLLM reports for each tier's primary
  deployment. Connection, timeout, rate-limit and service errors raise `LLMUnavailable`, so `llm` tests skip
  instead of erroring when Ollama is down.
* Q8: `LLMResult.model` (and so the run record's `calls[].model`) is the model that actually answered, after
  fallbacks. LiteLLM cache entries store it as `served_model`.
* Answers from LiteLLM profiles are cached under `var/llm_cache/part2/<profile>` (gitignored), never in the
  committed Claude cache.
* Tests: unit tests inject a fake router. One live test (`local_llm` marker) runs only with `-m local_llm`. An
  autouse fixture clears `A2A_LLM_PROFILE` for every test not marked `llm`, `local_llm`, `spike` or `slow`.

**Part 1 (VibeCoded PR-002).** `accum.llm_cache.CachedLLM` (note extraction, backfill, the question/answer loop)
resolves a profile the same way, from `config.yaml` `llm.profile` / `llm.profiles` (one tier, `default`). The
`claude` profile keeps the existing call, model, cache key and cache dir (`tests/fixtures/llm_cache`). LiteLLM
answers are cached under `var/llm_cache/part1/<profile>`. A truncated reply still raises `RuntimeError`; a reply
that is not a JSON object raises `ValueError`, as `json.loads` did. The spike tests S1/S2/S5 are unchanged: they
probe Graphiti's own Anthropic client and stay Claude-only. Measured once, SYN-001's six notes on gemma3:4b:
44 facts, precision 0.09, recall 0.33 (thresholds are 0.90 / 0.85), about 50 s per note. Local models exercise
the extraction path, not its quality.

**Consequences.**
* Free-model results show the pipeline works on real, imperfect output. They say nothing about clinical quality:
  a 4B local model proposes off-scale retest intervals and thin citations, which verify/patch then has to handle.
* `effort` is ignored by LiteLLM profiles (`drop_params`). It still appears in the cache key; harmless.
* Prompt caching (`cache_breakpoints`) applies only to the `claude` profile. A LiteLLM call sends the user blocks
  joined as one string.
* Editing `models.yaml` changes `config_versions`, and so snapshot ids and every cache key (as in ADR P2-009).
  Switching profiles by env var does not touch the file, so snapshot ids stay the same across profiles; the
  cache key still differs through the model id.
* The `free` profile's model ids are provider names that change over time. They were not called in this
  session (no keys). Ollama at the end of each chain keeps a run going if they fail.

**Addendum (VibeCoded PR-003, 2026-12-05).**
* A `gemini` profile (Gemini free tier only, no Ollama fallback) was added after the local profile overheated the
  laptop. Model ids were checked against the Gemini models API: `gemini-2.5-*` is still listed but answers 404 for
  new users, so the profile uses `gemini-3.5-flash-lite` (cheap) and `gemini-3.5-flash` (doctor, adjudicator).
  Gemini 3.5's thinking tokens count against `max_tokens`, so the caps are 4000/8000/8000.
* The LiteLLM backend loads `.env` before checking provider keys.
* Real output found two defects the fake model could not: `scripts/demo_part2.py` read a registry method that
  does not exist (every `--model real` step crashed), and the digest kept "X" and "X (abbr)" as two hypotheses.
  Both are fixed and tested.
* (VibeCoded PR-005) A `colab` profile runs `gemma4:12b` (fallback `gemma3:12b`) on a free Colab T4 reached through
  `OLLAMA_API_BASE`. `scripts/colab_ollama_cell.py` sets up the server and tunnel, and checks that the model returns
  schema-valid JSON before printing the URL. Models were picked against the Ollama registry: 14B models (9.0-9.3 GB)
  leave too little memory for four parallel 16k contexts on 15 GB; 20B+ models do not fit.
* (VibeCoded PR-006) **Pacing.** LiteLLM profiles may set `max_concurrency` (a process-wide semaphore per profile)
  and `rpm`/`tpm` (a 60 s sliding window per model; a deployment may override the profile). A call reserves its
  estimated prompt tokens and settles the actual usage. Doctors still submit in parallel, but with
  `max_concurrency: 1` they run one at a time. Their prompts are built independently, so isolation (Q2) is
  unchanged; only wall-clock time grows. Caps: `local` 1, `colab` 2 (the Colab cell's `OLLAMA_NUM_PARALLEL`
  matches), `gemini` 1, `groq` 1, `free` 1. `claude` (native SDK) is unchanged.
* **`groq` profile.** Measured on the owner's key: 1,000 requests/day and 8,000 tokens/min per model; Groq no
  longer serves Llama models (the `free` profile's `groq/llama-*` ids were dead and are replaced). Cheap
  `gpt-oss-20b` (reasoning low), doctor `gpt-oss-120b` (reasoning medium), adjudicator `qwen3.8-27b` → fallback
  `gpt-oss-120b`. That is three separate buckets, paced at 7,000 tokens/min and 25 requests/min.
* (VibeCoded PR-007) A provider's server-side JSON-schema rejection (Groq: HTTP 400 "Failed to generate JSON",
  `json_validate_failed`) is returned as an invalid output (`invalid_json`, uncached, the provider's message as
  `raw`), like unparseable JSON. The pipeline repairs or abstains. Other 400s still raise.
* (VibeCoded PR-008) **Effort in the cache key.** The key's `effort` is `Profile.effort_for(tier)`: the primary
  deployment's own `reasoning_effort` when it sets one, else the profile's `effort` map. Before, a deployment's
  `reasoning_effort` was sent to the model but not keyed, so changing it would have replayed answers made at the old
  effort. Claude keys are unchanged (plain model-id deployments); Groq keys changed only for the doctor tier. The
  `groq` doctor tier runs at `low` effort with `qwen/qwen3.8-27b` as fallback: at `medium` the 60 doctor calls of one
  eval spent ~2,000 output tokens each and exhausted gpt-oss-120b's 200k tokens/day free cap.
* (VibeCoded PR-009) **Model log.** `LiteLLMBackend.complete_json` returns a `Completion` named tuple with the
  model's reasoning (`message.reasoning_content`, else `message.reasoning`, else `thinking_blocks`; Groq gpt-oss
  returns it even with a `json_schema` response format, Groq qwen returns none). New Part 2 cache entries keep
  `reasoning`, `role` and `doctor_id` beside the answer (not in the key); the run store has a nullable
  `calls.reasoning` column, added to existing stores with `ALTER TABLE` (rows stay append-only). The reasoning is
  model output for people to read: it never enters another prompt, so Q1/Q2 isolation is unchanged. Readers:
  `scripts/show_reasoning.py`, and the app's Run trail → Prompt viewer. The `claude` path does not record thinking yet.
