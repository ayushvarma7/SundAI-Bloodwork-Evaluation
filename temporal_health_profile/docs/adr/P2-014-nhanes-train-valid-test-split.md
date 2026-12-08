# ADR P2-014: A fixed NHANES train / valid / test split; evals read only the test split

Status: accepted · 2026-12-05 · designdoc 7.x (NHANES sample, bias B4), designdoc2 P2-15, ADR P2-012

**Found.** No split existed. Both evals, the pytest NHANES fixtures, the Part 1 demo and the Streamlit app drew from
the whole 8,965-adult file with `sample_rows(rows, n, seed, strata)`. `strata` first takes each column's min and max
across the whole file. The recipe called itself a "test sample", but the eval adults were the same people the code
was built and debugged on. Now that real models run (ADR P2-013) and prompts and thresholds will be tuned, the
reported numbers need adults nobody has tuned on. The team repo's only split (`ml/e1_tree.py`, 70/30 inside one
analysis script, a different CSV, no validation set) is not reusable.

**Decided.**
* Every adult is assigned by SEQN alone: `u = int(sha256("<salt>|<SEQN>")[:15], 16) / 16**15`, bucketed by
  cumulative ratios train 0.70, valid 0.15, test 0.15. Salt `a2a-nhanes-2017-2020-v1`. Both are in `config.yaml`
  (`nhanes.split`). The assignment does not depend on row order, sampling seed or rebuilds; a SEQN never moves.
* `scripts/split_nhanes.py` writes `config/splits/nhanes_2017_2020.csv` (committed, reviewable) and a manifest with
  the source SHA-256, counts and a balance table. `--check` exits 1 if the committed file and the data disagree.
  Result: train 6,287 / valid 1,298 / test 1,380. Age, % female, % HbA1c ≥ 6.5 %, % HbA1c missing and mean LDL
  are within about 1.5 points (LDL within 5 mg/dL) across splits, without stratifying.
* Usage:
  * `test`: `eval/run_eval.py` and `eval/part2/run_eval.py` only (default `--nhanes-split test`). Strata extremes
    are taken within the split.
  * `valid`: the evals with `--nhanes-split valid`, for choosing models, prompts and thresholds.
  * `train`: `tests/nhanes_helpers.load_sample`, `scripts/demo.py`, the Streamlit app, any inspection.
* Guards (`tests/test_nhanes_split.py`): disjoint and complete, ratios within 1.5 points, committed file equals the
  recomputation, eval sample ⊂ test with the test split's own extremes, pytest sample ⊂ train, and a source scan:
  neither eval calls `sample_rows` directly, and both default to `test`.

**Consequences.**
* The committed eval reports were regenerated on the test split, with the same verdicts. Part 2 (fake): only the
  ADR P2-011 recall row fails; clean-adult false alarms 0/27 (was 0/28 on the whole file). Part 1: deterministic
  rows pass (round-trip 100 % of 6,008 values); LLM rows NOT RUN without a key.
* pytest NHANES fixtures no longer see the whole file's extreme rows, only train's. All tests still pass.
* SEQN 109679, hand-picked by `test_p2_10_quick.py` as a clean adult, is in train; unchanged.
* Rules: never tune on `test`; any threshold set from NHANES (for example a future NHANES reference range,
  ADR P2-012) is set on `train`/`valid`. `config/splits/` is shared by Part 1 and Part 2.
* Earlier thresholds were tuned on synthetic fixtures (for example `min_rare_score` on SYN-003, ADR P2-005), not on
  NHANES, so nothing needs re-tuning.
