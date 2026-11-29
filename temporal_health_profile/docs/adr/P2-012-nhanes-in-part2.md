# ADR P2-012: How NHANES rows behave in Part 2 (dates, reference ranges, "clean")

Status: accepted for the eval; two items open · 2026-11-29 · designdoc2 P2-5, P2-10 (Q1), P2-15

**Found.**
1. **Dates.** Part 1 stores NHANES 2017–2020 facts with `valid_from` 2017-01-01 at cycle precision, and
   `recorded_at` at ingestion time. The variable builder looks back `window_days` (365) from `valid_at`, so a run
   dated after 2017-12-31 sees every lab variable as missing and no rule fires. A run with `known_at` before the
   ingestion time sees no facts at all.
2. **No reference ranges.** NHANES files carry no laboratory reference ranges, so Part 1 stores none. Triage
   reads out-of-range status from the source's own range only (designdoc2 5.7, `use_source_reference_range`), so
   `any_out_of_range` never fires for an NHANES adult and every NHANES run triages as `quick`.

**Decided.**
* The P2-15 eval and the Q tests run NHANES at `valid_at = 2017-12-31` with `known_at` = now
  (`eval/part2/run_eval.py` `NHANES_VALID_AT`). At that date the production rules fire 135 times across the
  200-adult sample.
* "Clean NHANES adult" for the false-alarm metric uses adult intervals in `eval/part2/clean_ranges.yaml`, used only
  to pick the subset. They are never written to the graph and never shown to a model. Triage keeps using source
  ranges only.

**Consequences.** On NHANES the false-alarm metric mostly measures the quick pass, and on the fake model it is
structural (the scripted quick pass only proposes `monitor`). It becomes meaningful with the real model.

**Open.**
1. Should Part 1 attach published reference ranges to NHANES lab facts (as `reference_range`, with a source), so
   triage can route NHANES adults with abnormal values to `small`/`full`? This changes Part 1 data and needs the
   same review as the mapping YAML.
2. Should the variable window for cycle-precision facts use the end of the cycle (2020-03-31) instead of
   `valid_from`?
