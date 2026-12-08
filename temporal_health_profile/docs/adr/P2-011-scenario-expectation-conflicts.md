# ADR P2-011: Two scenario expectations conflict with the rules track and the spec's own routing

Status: **SYN-002 decided 2026-12-07 (option 2, see below; VibeCoded PR-012) · SYN-001 deferred by the owner 2026-12-07 (see below; VibeCoded PR-011)** · 2026-11-29 · designdoc2 section 10.2 (scenario table), Q6, P2-5,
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

## Decision for SYN-001: deferred (owner, 2026-12-07; VibeCoded PR-011)

The owner decided that nothing rules-related changes for now: the rules track is meant to be messy. Both SYN-001
options touch rules (the expected rule id, or the fixture rule table), so SYN-001 is **deferred, not resolved**. It
stays a known conflict: the scenario test still xfails with this ADR's name, and every other expectation and scan
must still pass. The eval keeps counting it as a miss, so scenario must-include recall is 13/14 = 0.929 at best
while it is deferred. Nothing was weakened: the expectation, the threshold (0.9), the fixtures and the rules files
are unchanged.

## Decision for SYN-002 (owner, 2026-12-07; VibeCoded PR-012)

Option 2, with two world-context changes shipped alongside it.

1. **Family-history triage signal.** New flag `family_history` (`config/triage.yaml`,
   `signals.family_history.relations`): a first-degree relative (mother, father, parent, sister, brother, sibling,
   daughter, son, child) with a condition recorded as present. `depth.quick_if` adds `and not flags.family_history`,
   so such a person never gets the quick pass. Q6 holds: it is the person's own record, never a fired rule.
   Relatives' facts are read for this flag only; every other signal still uses the person's own facts, so a
   relative's lab or symptom never fires out-of-range, symptom or cluster flags. A second-degree relative alone
   (SYN-002's maternal aunt) does not trigger it. This is a change to designdoc2 P2-5 (triage).
2. **Card matching knows whose fact it is** (`act/context/matcher.py`, an extension of designdoc2 section 5.4's
   grammar). A concept leaf matches only the person's own facts unless it says `subject: family_member`
   (optionally `relation_in: [...]`). `phenotype_count_at_least` and the `c.age` fallback use the person's own
   facts. New leaf option `value_contains: [...]` (case-insensitive substring), because extracted condition names
   vary in wording. Before this, a card about the person's own condition would have fired on a relative's; none of
   the 12 existing cards hit that with the scenario patients, and none changed selection.
3. **Card `screen-uspstf-brca`** (screening; lenses generalist-prevention and prevention specialist): USPSTF 2019,
   grade B, still current on 2026-12-07 (the USPSTF page lists an update in progress; the card expires 2027-12-31
   so it is re-checked). It applies unless the person is recorded as male (sex is often unrecorded in notes) and a
   relative has breast, ovarian, tubal or peritoneal cancer. The statement's ancestry clause is left out (Q9).

Effect on SYN-002: depth `small`, wellness mode, seats generalist-prevention, coach and steward; the snapshot carries
the BRCA card. The expectation now passes without an xfail; SYN-002 is removed from `KNOWN_CONFLICT` in
`tests/part2/test_p2_scenarios.py` and `eval/part2/run_eval.py`. The fake-model eval passes overall (recall 13/14 =
0.929; the one miss is SYN-001). Live check on the `groq` profile: the expectation and the must-not-include both
held. Generalist-prevention cited the mother's and aunt's cancers and the card in a risk-assessment visit, and no
second genetic-counselling referral was made. The quality caveats of that run are in VibeCoded PR-012.
