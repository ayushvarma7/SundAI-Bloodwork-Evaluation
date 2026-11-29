# ADR P2-004: Additions to the section 5 contracts

Status: accepted · 2026-11-29 · designdoc2 section 5 (5.2, 5.3, 5.4, 5.9, 5.10, 5.12, 5.13)

**Found.** The Pydantic sketches in section 5 are not enough to build the pipeline. Some fields the later phases
need have no home, and one type is too narrow. Every addition below is optional with a default, so a record
written without it still validates. All models keep `schema_version` (currently 1).

**Decided.** `src/act/contracts.py` adds these fields:

| Model | Field | Why | Used in |
|---|---|---|---|
| `VariableValue` | `status: str \| None` | `needs_signoff` from `variables.yaml` until the rules team confirms a definition; shown in the doctor view (ADR P2-001) | `consolidate/render.py` |
| `Snapshot` | `fact_alias: dict[str, str]` | short `f<n>` ids shown to the LLM, mapped to Part 1 fact ids; citations resolve through it | `run/snapshot.py`, `verify.py`, write-back (ADR P2-010) |
| `Snapshot` | `concepts: dict[str, dict]` | frozen concept metadata (name, kind, codes, unit) for the slice, so blocks and the rare matcher read HPO codes without calling the registry mid-run | `run/snapshot.py`, `rare_matcher.py` |
| `Snapshot` | `focus: str \| None` | the clinician's question from a manual trigger; rendered in the doctor frame | `run/trigger.py`, `prompts.py` |
| `Snapshot` | `last_run_at: datetime \| None` | `new_symptoms: {since: last_run}` in `triage.yaml` needs the previous run time | `pipeline.py`, `triage.py` |
| `SnapshotLLMView` (dataclass, new) | whole type, plus `extras` | the rules-free view prompt builders receive (section 9.1); `extras` carries triage outputs (baseline flags, rare matches, mode, depth) | `Snapshot.llm_view()`, `run/snapshot.py` |
| `DigestItem` | `draft_refs: list[list[str]]` (doc: `list[str]`) | each ref is a `(doctor_id, aid/hid)` pair, as the doc's own comment says | `digest.py` |
| `DigestItem` | `items: list[dict]` | the proposing drafts' items, kept internally for merging; never shown to doctors | `digest.py` |
| `PanelPlan` | `verification: dict` | violations, unverified items and the critic result from P2-9 | `llm_track/track.py` |
| `PanelPlan` | `seats: dict[str, str]` | per-doctor status (`ok`, `abstained`, `low_trust`) | `llm_track/track.py` |
| `PlanEntry` | `frozen: bool` | the final loop freezes an entry as `tracks_disagree`; the stop condition skips frozen entries | `final_loop/routes.py`, `final_loop/stop.py` |
| `RunRecord` | `degraded_reasons: list[str]` | why a run ended `degraded` (skipped budget steps or the loop stop reason) | `pipeline.py` |
| `RunRecord` | `started_at: datetime \| None` | finds the last run for `last_run_at` | `pipeline.py` |
| `ReviewDecision` | `added_actions: list[dict]` | clinician-added actions (FB7); unknown targets or action types go to the vocabulary queue | `feedback/review_feedback.py` |

Also `snapshot_id` is a hash over the body including `fact_alias`, `concepts`, `focus` and `last_run_at`
(`run/snapshot.py`), so two runs that differ only in focus or last-run time get different snapshot ids.

The card grammar (5.4) also gains one leaf, evaluated by `src/act/context/matcher.py`:
`{phenotype_count_at_least: N}`, true when N or more distinct present findings carry an HPO code. It is used by
`config/cards/genetics/gen-heritable-connective-tissue.yaml`.

**Consequences.** The spec's section 5 is no longer the full contract; this ADR and the docstrings in
`contracts.py` are. Since `focus` and `last_run_at` enter the snapshot hash, a scheduled re-run of an unchanged
record still gets a new snapshot id, and so new nonces (ADR P2-006) and cache misses.
