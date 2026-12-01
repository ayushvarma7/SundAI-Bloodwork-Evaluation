# Part 2 demo (designdoc2 section 14)

`scripts/demo_part2.py` runs the seven demo steps headless, from a fresh database, and prints
PASS / FAIL / BLOCKED with evidence for each, then a summary with per-step runtimes.

## Running it

```
docker compose up -d                                   # FalkorDB on port 6390
.venv/bin/python scripts/demo_part2.py                 # scripted fake model, graph store (default)
.venv/bin/python scripts/demo_part2.py --memory        # in-memory fact store instead of FalkorDB
.venv/bin/python scripts/demo_part2.py --model real    # RealLLM through the record/replay cache
```

- **Fresh database.** Each run uses a new FalkorDB namespace (`demo_p2_<random>`) and a wiped workspace
  (`var/demo_part2_ws`). The namespace is dropped at the end. If FalkorDB is not reachable, the script falls back to
  the in-memory store and says so in its first lines.
- **Rules.** The fixture rule set (`tests/fixtures/part2/rules`: `GLY_URGENT_TEST`, `ALT_RECHECK_TEST`, ...) via
  `tests.part2.helpers.fixture_cfg()`, because the scenarios are written against it.
- **Exit code.** 0 when no step FAILs. BLOCKED steps (missing key, missing eval harness) are listed in the summary
  but don't fail the run.
- **`--model real`.** This mode uses `RealLLM` and the Part 2 record/replay cache. Without `ANTHROPIC_API_KEY` /
  `ANTHROPIC_AUTH_TOKEN`, every step reports BLOCKED. `--allow-cache-only` tries anyway and uses only cached
  responses; a cache miss is reported as BLOCKED.

## The fake model is a test double

With `--model fake` (the default), every model output comes from the hand-written scripts in
`tests/fixtures/part2/fake_llm_scripts/` (and, in step 6, one scripted rule-drafting response). Those outputs are
**scripted test doubles**, not model reasoning. The demo then shows the **mechanics**: urgent routing, track
isolation, digest and adjudication plumbing, verification, consolidation, the final loop, review write-back and
feedback. It does not show clinical quality. Quality is measured only on the real model.

## What each step shows

1. **Urgent path (GLY-URGENT).** A random glucose of 450 mg/dL fires `GLY_URGENT_TEST`. The alert row's `at_ns` is
   compared with the run's `llm_track_start` marker and with the first LLM call's `at_ns`. The step passes when the
   alert was written before either of them.
2. **Two tracks, one merge (SYN-007).** ALT 72 U/L the day after a 100 km ride. The step prints the loop's pass
   trail and pass 0 side by side (the rule plan on the left, the panel plan on the right). It passes when the
   `ALT_RECHECK_TEST` item is in the final plan with its rule text verbatim, and its entry is `tracks_disagree`
   and/or flagged `applicability_questioned` (with the exercise reason and card). The scenario's own expectations
   are checked too.
3. **Isolation proof.** For SYN-007 and the first SYN-003 run, it prints each seated doctor's manifest: the blocks
   it saw (core plus its own lens), the fact aliases and the context cards. It checks that no doctor prompt holds
   another doctor's nonce or any rule id. It then lists the isolation, boundary and sensitive scans for every run in
   the demo, and all must be zero.
4. **Rare case (SYN-003).** The step runs at depth `full` with the zebra hunter in seat 3, and checks for a
   `consider` connective-tissue hypothesis with at least 2 citations. A clinician rules it out through
   `writeback.submit_review`, which goes through Part 1's deterministic `clinician_review` mapper. On the re-run,
   the same scripted zebra hunter raises it again, citing only the old facts. Verification removes it
   (`reraise_without_new_evidence`), and every doctor's core block shows `RULED OUT by clinician: ...`.
5. **Healthy tracker (SYN-006).** Wellness mode. The plan has going well, watching (the falling ferritin, citing
   its values) and work on, with no referral and no zebra hunter.
6. **Data structure evolves.** Both SYN-003 runs request `family_joint_hypermobility`. After the second vote, the
   field is active in the Part 1 registry and a backfill job ran. The panel-only genetics referral is accepted by a
   clinician in 3 runs: both SYN-003 runs plus a second person. With 3 runs it reaches `min_candidate_support`, so
   it is exported to `candidate_rules.csv` in the rules team's format. The trigger is drafted by the scripted
   double on the fake model and must pass `cfg.binding.check` (the rules team's own `safe_expr` checker). The
   exported row is then loaded with their loader on a scratch copy of the rule table. The live rule set is never
   touched.
7. **Eval report.** Runs `eval/part2/run_eval.py` as a subprocess if it exists, and reports its exit code. The step
   is BLOCKED if the file is absent.

The scenario expectations for each step are in `tests/fixtures/part2/scenarios/<id>.yaml`.
