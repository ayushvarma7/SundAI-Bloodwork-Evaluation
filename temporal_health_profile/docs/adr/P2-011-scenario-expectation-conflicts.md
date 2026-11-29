# ADR P2-011: Two scenario expectations conflict with the rules track and the spec's own routing

Status: **open, needs a human decision** · 2026-11-29 · designdoc2 section 10.2 (scenario table), Q6, P2-5,
P2-10

The design doc's rule 4 says: never weaken a test to make it pass; if a test looks wrong, write an ADR and ask.
These two expectations look wrong. They are left failing, marked as known conflicts.

## 1. SYN-001 must include `DM_RANGE_A1C`

**Found.**
* Scenario table (10.2) and `tests/fixtures/part2/scenarios/SYN-001.yaml`:
  `must_include: {type: rule_entry, rule_id: DM_RANGE_A1C}`.
* `DM_RANGE_A1C` is pathway `A` (`hba1c >= 6.5 and missing(fpg)`), in both `rules/rule_table.csv` and the fixture
  table. `schemas/rule_table.schema.md`: "A = no known diabetes, B = known diabetes". The rules engine skips
  rules whose pathway is neither `any` nor `env["pathway"]`, and pathway is `B` when `has_diabetes` is true
  (ADR P2-001, 1.6).
* SYN-001 has a recorded condition "type 2 diabetes mellitus" (valid from 2024-03-04) and HbA1c 7.4 % on
  2025-06-10. Part 2's `has_diabetes` is true from that condition, so the engine evaluates pathway B and
  `DM_RANGE_A1C` cannot fire. That is correct: a diagnostic-range rule is for people not yet diagnosed.
* The production rule for this situation is `DM_A1C_ABOVE_GOAL` (pathway B,
  `(age < 65 and hba1c >= 7) or (age >= 65 and hba1c >= 8)`, high, 90 days). SYN-001 is 52 on the run date
  (born 1973-02-14), so it would fire on the production table. The fixture rule table used by the scenario tests
  has no pathway-B rules.

## 2. SYN-002 must cite a family-history fact

**Found.**
* Scenario table: "family-history fact cited by at least one hypothesis or action";
  `SYN-002.yaml`: `must_include: {type: cites_concept, concept: c.condition, subject: family_member}`.
* Triage uses data only (Q6). SYN-002 has nothing out of range, no change beyond its own variation and no new
  symptoms, so `quick_if` holds and depth is `quick`. There is no family-history triage signal.
* The quick pass (P2-10, `quick_pass.py`) receives `core, goals_lifestyle, wearables, baseline_flags,
  cards:screening`. There is no `family_history` block, so the quick-pass prompt never shows a family-member fact
  or its alias, and its output has nothing to cite.
* With doctors seated, the expectation holds: `prevention_specialist` and `zebra_hunter` have `family_history`
  in their lens. `test_syn002_family_history_cited_when_doctors_are_seated` forces depth `small` and passes.

## What the code does now

* `tests/part2/test_p2_scenarios.py` lists both as `KNOWN_CONFLICT`. The scenario still runs end to end; every
  other expectation and the zero-tolerance scans (isolation, boundary, sensitive) must still pass; then the test
  calls `pytest.xfail` naming this ADR. Nothing is weakened, and a third failure in the same scenario fails the
  test.
* `tests/fixtures/part2/fake_llm_scripts/SYN-002.yaml` explains why only the forced-small run can cite family
  history.
* `eval/part2/run_eval.py` has the same `KNOWN_CONFLICT` set. It counts both as misses in scenario recall like
  any other miss; the set only labels them in the report.

## Options for the human

For SYN-001:
1. Change the expectation to `DM_A1C_ABOVE_GOAL` (and add a pathway-B rule to the fixture table, or run SYN-001
   against the production rules).
2. Remove the diabetes condition from SYN-001 so it tests the diagnostic pathway. This changes a Part 1 fixture.

For SYN-002:
1. Change the expectation to hold only at `small` or `full` depth, or drop it.
2. Add a family-history triage signal (for example, a first-degree relative with a cancer or cardiometabolic
   condition) that routes to `small`. This changes triage for every person with a family history.
3. Add `family_history` to the quick-pass lens. This makes every quick pass longer, and the quick pass may only
   propose `lifestyle`, `monitor`, `no_action` or a card's screening, so the citation would add little.
