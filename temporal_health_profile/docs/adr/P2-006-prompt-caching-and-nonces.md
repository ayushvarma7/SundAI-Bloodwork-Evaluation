# ADR P2-006: Prompt caching and deterministic canary nonces

Status: accepted · 2026-11-29 · designdoc2 P2-6 (layout, L4), P2-7, section 9.2 (D2); Part 2 change R5

## 1. Prompt caching

**Found.** P2-6 asks us to put everything shared across doctors first so it is cached, to check the model's
minimum cacheable prompt length, record it here, and not pad a prefix that is too short.

* The minimum cacheable prefix is **512 tokens** for all three tiers in `config/models.yaml`
  (`claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`), per the Claude API prompt-caching reference
  available in this session, which itself says to check the live docs before relying on the value. A prefix
  below the minimum is not an error: the request runs and nothing is cached.
* `config/models.yaml` records `min_cacheable_tokens: 512`. No code reads it today; it is documentation.

**Decided.**
* Doctor prompt layout (`src/act/llm_track/prompts.py`): `system` = `shared_contract.md`; `user[0]` = the core
  block (case card), byte-identical for every doctor (test L4); `user[1]` = this doctor's lens blocks;
  `user[2]` = persona stance, nonce and focus question.
* `src/act/llm/client.py` puts `cache_control: ephemeral` on the system prompt and on the user blocks listed in
  `LLMRequest.cache_breakpoints` (default `(0,)`, so after `user[0]`). Each request is a fresh, single user
  message.
* No padding. If system + core is under 512 tokens (likely for a short case card: `shared_contract.md` is about
  2,300 characters), the call simply isn't cached. We did not measure token counts per depth here; the API's
  `cache_read_input_tokens` is stored per call as `cached_tokens` in the run store (`run/record.py`) and summed by
  the budget, and is the place to check.

## 2. Record/replay cache key

Part 1's record/replay cache (ADR-004) is reused. `LLMClient.request_key` hashes: model id for the tier, effort,
`prompt_version`, `registry_version`, system, blocks and schema (Part 2 change R5). Changing a prompt file, a
persona, the model mapping or the registry invalidates the entry. Cache location:
`tests/fixtures/llm_cache/part2` (`cache_dir` in `models.yaml`); `cache_mode: record` by default.

## 3. Deterministic nonces

**Found.** The doc's glossary calls the canary nonce "a random token", and the layout shows
`draft_nonce: <random 12 chars>`. A random nonce sits in `user[2]`, so every run's prompt would differ, and the
record/replay cache could never replay a doctor call. Runs would not be reproducible (Q8).

**Decided.** `nonce_for(snapshot_id, doctor_id, salt="")` = 12 characters (base 36) taken from
`sha256("nonce|<snapshot_id>|<doctor_id>|<salt>")`. `build_doctor_prompt` calls it with no salt.

**Why it still works as a canary.**
* Nonces differ per doctor within a run, and per snapshot. `run/scans.py` collects each doctor's nonce from the
  call metadata and flags any doctor prompt (first pass or re-ask) that contains another doctor's nonce (D2).
* `doctors.py` marks a draft `abstained` if `draft_nonce` does not echo its own prompt's nonce.
* The nonce is not secret from the code, only from the other doctors. Neither the snapshot id nor the hash input
  appears in any prompt.

**Consequences.**
* Re-running the same snapshot gives the same nonces. A leak between two runs of the same snapshot would not be
  told apart from a correct echo; the scans only compare calls within one run.
* A child snapshot (after `request_data`) or any change to the snapshot body (including `focus` and
  `last_run_at`, ADR P2-004) changes the snapshot id, so all nonces change.
* `salt` is unused; it exists for a future case where two prompts for the same doctor in one snapshot need
  different nonces.
