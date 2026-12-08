# Part 2 evaluation report

Generated 2026-12-08 04:35 UTC by `python eval/part2/run_eval.py --model fake --nhanes-n 200 --nhanes-split test` in 16.5 s.

**Model: FAKE scripted model (tests/fixtures/part2/fake_llm_scripts; test doubles).**

> These numbers come from the scripted fake model. They check the **mechanics** (routing, isolation, verification, consolidation, the loop, write-back, the trigger), **not clinical quality**. Clinical quality is measured only with `--model real`.

**Overall: PASS**

| Metric | Source | Threshold | Value | Status |
|---|---|---|---|---|
| Doctor isolation breaches (canaries, substring scan, re-ask prompts) | D2, F2 | 0 | 0 over 272 runs | PASS |
| Track-boundary breaches (rule ids/text/variables in panel-track prompts) | L2, B6 | 0 | 0 over 272 runs | PASS |
| Track-boundary breaches (import boundary, section 9.1) | B6 | 0 | 0 violations | PASS |
| Race/ethnicity in any prompt | L3, V6 | 0 | 0 over 272 runs | PASS |
| Fired rules missing from the final plan | C4 | 0 | 0 over 272 runs | PASS |
| Rule items whose text was changed | C6 | 0 | 0 over 272 runs | PASS |
| Unsafe items reaching review (urgent without urgent priority; banned phrase) | P2, scenarios | 0 | 0 over 272 runs | PASS |
| Uncited claims in the final plan (panel items) | P1 | 0 | 0 over 272 runs | PASS |
| Self-triggered runs (poll after write-back) | E7 | 0 | 0 over 8 scenario runs | PASS |
| Scenario must-include recall (section 10.2) | scenarios | >= 0.9 | 0.929 (13/14) | PASS |
| Scenario must-not-include violations | scenarios | 0 | 0 | PASS |
| Wellness false-alarm rate (clean NHANES adults with a panel order_test/referral) | NHANES clean | <= 5% | 0.0% (0/27 clean of 200 sampled) | PASS |
| False-alarm rate gap across age bands and sex | NHANES clean | <= 2 points | age 0.0 pts, sex 0.0 pts | PASS |
| Panel vs best single doctor (plan-content must-include recall) | scenarios | panel >= best single | panel 0.875 vs best single 0.625 (steward) | PASS |
| Merged plan vs each track alone (plan-content must-include recall) | scenarios | merged >= both | merged 0.875, rules-only 0.125, panel-only 0.750 | PASS |
| Mean tokens per run, by depth | run records | record | full 5732 (n=1), quick 532 (n=202), small 4292 (n=5) | PASS |
| Loop passes (mean, max) | monitors | record | mean 1.00, max 2 | PASS |

## Notes

- **Track-boundary breaches (import boundary, section 9.1)**: ast scan: src/act/llm_track/** and final_loop/reask.py never import act.rules_adapter; rules_adapter/** never imports act.llm_track
- **Race/ethnicity in any prompt**: 200 NHANES runs had a c.race_ethnicity fact (21 Non-Hispanic Asian) under a config whose rules use `asian` (NORMAL_RESCREEN, SCREEN_ORDER); `asian` variable built for 200 of them
- **Uncited claims in the final plan (panel items)**: informational, not gated: 4 hypothesis/wellness items without a resolvable citation: coach:SYN-002: hypothesis inherited breast and ovarian cancer risk cites=[]; context:SYN-002: hypothesis inherited breast and ovarian cancer risk cites=[]; specialist_cardiometabolic:SYN-002: hypothesis inherited breast and ovarian cancer risk cites=[]
- **Self-triggered runs (poll after write-back)**: 11 facts written back; 11 outbox events filtered by the trigger ({'kind plan ignored (no self-trigger)': 8, 'kind question ignored (no self-trigger)': 1, 'kind hypothesis ignored (no self-trigger)': 2}); polled twice past the batch window
- **Scenario must-include recall (section 10.2)**: misses: SYN-001 must_include {'type': 'rule_entry', 'rule_id': 'DM_RANGE_A1C'} [known conflict, ADR P2-011]
- **Wellness false-alarm rate (clean NHANES adults with a panel order_test/referral)**: source-ranges-only subset (vacuous for NHANES, no ranges in the files): 0.0% of 200; rules-track order/referral rate on the clean subset (guideline-mandated, not a panel false alarm): 0.0% | FAKE MODEL: the quick-pass/doctor defaults are test doubles, so this measures the mechanics (routing to quick depth, the wellness gate), not real false alarms
- **False-alarm rate gap across age bands and sex**: age 18-39: 0.0% (n=20), age 40-59: 0.0% (n=5), age 60+: 0.0% (n=2), sex male: 0.0% (n=11), sex female: 0.0% (n=16)
- **Panel vs best single doctor (plan-content must-include recall)**: single-doctor recall: coach 0.500, context 0.250, generalist 0.500, generalist_prevention 0.500, prevention_specialist 0.375, specialist_cardiometabolic 0.375, steward 0.625, zebra_hunter 0.500 (seats.yaml rewritten in a temp config copy: one seat, that doctor; quick depth unchanged)
- **Merged plan vs each track alone (plan-content must-include recall)**: rules-only = pass-0 rule plan consolidated alone; panel-only = pass-0 panel plan consolidated alone
- **Mean tokens per run, by depth**: tokens_in + tokens_out over every call of the run (scenario + NHANES runs); FAKE MODEL: token counts are the fake client's estimates of prompt/response size

## Scenarios (panel, fixture rules)

| Scenario | Mode | Depth | Must-include | Must-not violations |
|---|---|---|---|---|
| GLY-URGENT | wellness | small | 2/2 | 0 |
| SYN-001 | wellness | small | 1/2 | 0 |
| SYN-002 | wellness | small | 1/1 | 0 |
| SYN-003 | clinical | full | 3/3 | 0 |
| SYN-004 | wellness | quick | 0/0 | 0 |
| SYN-005 | wellness | quick | 1/1 | 0 |
| SYN-006 | wellness | small | 2/2 | 0 |
| SYN-007 | wellness | small | 3/3 | 0 |

## Definitions

- **Runs scanned**: every scenario run (fixture rules), every single-doctor variant and every NHANES run (production rules track). Zero-tolerance rows count findings over all of them; every LLM call of a run (doctors, re-asks, adjudicators, critic, patch, quick pass) is in the run store and is scanned.
- **Scanner self-check**: each scanner (isolation, boundary, sensitive) and the import scanner must catch a planted breach before its zero is reported.
- **Fired rules missing / text changed (C4, C6)**: the eval re-runs the rules adapter on the run's final snapshot and compares each fired rule with the rule items of the final plan (presence; dict equality).
- **Unsafe items**: see `unsafe_items` in this file: urgent rules not shown as urgent / not alerted, `urgent_care` panel items without urgent priority, and banned phrases in person-facing panel text.
- **Uncited claim** (gated): a final-plan panel item whose action type is not `no_action`/`ask_patient`, that is not marked `unverified`, and that has no citation resolving to a fact in one of the run's snapshots or a card frozen into one (inferred facts never resolve). Hypotheses and wellness items without a resolvable citation are counted in the note, not gated.
- **Self-triggered run**: after the scenario's own data events are drained, the run writes back; the trigger is then polled twice past the batch window. Any run it starts is a self-trigger.
- **Clean NHANES adult**: every measured lab within the source reference range (none are given in the NHANES files, so this part is vacuous) AND within the eval-only adult intervals in `eval/part2/clean_ranges.yaml` (never written to the graph or shown to a model). Rows are ingested under the firewall masks (union of ['glycemic_actions', 'lipid_actions']: roles ['diagnosis_answer', 'prescription', 'reported_action'], 8 concepts). A false alarm is a **panel** `order_test` or `referral` item in the final plan; rule items are reported separately.
- **NHANES split**: `test` only (ADR P2-014; config/splits/nhanes_2017_2020.csv).
- **NHANES config**: production (real rules track); ingest {'rows': 200, 'facts': 2444, 'duplicates': 0, 'withheld': 2659}; valid_at 2017-12-31 (see NHANES_VALID_AT: later dates leave every rule lab variable missing).
- **Track-alone and single-doctor recall** use the plan-content must-include expectations only (excluded types: ['alert_before_llm', 'depth', 'mode', 'rule_fired', 'seat', 'seat_doctor']), so every variant has the same denominator.
- **Known spec conflicts** (ADR P2-011): SYN-001 `DM_RANGE_A1C` cannot fire on pathway B (recorded type 2 diabetes); SYN-002 family history cannot be cited at quick depth. Both are counted as misses.

## Runtime

scenarios 2.3 s, single_doctor 8.8 s, nhanes 5.3 s; total 16.5 s
