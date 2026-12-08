# ADR P2-002: Seat and triage conditions, and the `*` wildcard in consolidation

Status: accepted (evaluator) · wildcard scope deferred by the owner 2026-12-08 (VibeCoded PR-014) · 2026-11-29 · designdoc2 5.7, P2-5,
P2-11

## 1. Seat and triage conditions

**Found.** Section 5.7 asks for a minimal whitelist evaluator over `mode` and `flags.*`, reusing the rules
team's `safe_expr` if it can, and an ADR otherwise. `../backend/app/guideline/safe_expr.py` cannot evaluate these
conditions:

* Its `_check` allows only `BoolOp, UnaryOp, Compare, BinOp, Name, Constant, Call`. There is no `ast.Attribute`,
  so `flags.cardiometabolic_signal` raises `ExprError`. String constants are allowed, so `mode == 'wellness'`
  would work on its own.
* `evaluate` raises `ExprError` for any name missing from `env`. Seat and triage conditions want an unknown flag to
  read as false.
* The design doc forbids changing anything under `backend/app/guideline/` (rule 2), so we cannot add attribute
  access there.

**Decided.** `src/act/llm_track/expr.py` is Part 2's own evaluator. It is used only by `seats.py` and
`triage.py`, never for rule triggers (those still go through the rules team's engine, ADR P2-001).

* Allowed: names, `flags.<name>` (one level of attribute access on a dict), str/int/float/bool constants,
  `and`/`or`/`not`, `== != < <= > >=`, parentheses. Anything else raises `ExprError`. It parses with `ast` and
  never calls `eval()`.
* Unknown names and unknown flags evaluate to `False`.
* Triage env: `flags`, then `mode_clinical` (the result of `clinical_if`, used by `mixed_if`), then `mode`. Seat
  env: `mode`, `flags`, `depth`.
* `triage.py` checks `full_if` before `quick_if` (the YAML in 5.7 lists `quick_if` first). An unexplained cluster
  can exist with every lab in range and no new symptom; checking `quick_if` first would send it to the quick pass,
  where there is no zebra seat. Test B4 covers this with SYN-003.

**Consequences.** Two whitelists exist; they serve different inputs (rule variables vs. triage flags), and only
the rules team's one decides which rules fire. A typo in a flag name in `seats.yaml` or `triage.yaml` does not
fail: it reads as false and the seat falls back to its default. `config/schemas/seats.schema.json` checks only that
`when` is a string, and `load_config()` does not parse the conditions.

## 2. The `*` wildcard in `tests`

**Found.**

* `rules/notes.md`: "`|`-separated, `*` = test optional". The rules engine's merge key skips `*`. ADR P2-001 1.7
  reads it the same way.
* designdoc2 P2-11 says the opposite for consolidation: "`*` is kept as a wildcard target", and a rule with
  `(family, *)` links to any panel item of the same family.
* 10 of the production rules' vocab rows end in `*` (for example `DM_RANGE_A1C`: `repeat_test|diagnostic_visit`,
  `hba1c|*`).

**Decided (for now).** Consolidation follows the spec:

* `consolidate/normalize.py`: a rule item gets `(family(at), target)` for every action type and target; a rule
  with no tests gets target `*`. `cfg.normalize_target("*")` keeps `*`.
* `consolidate/match.py`: two items on different sides link when they share a key, when either has
  `(family, *)` and the other has the same family, or when they name the same non-`*` target in an incompatible
  family pair. A panel item with target `*` acts as a wildcard too, so swapping sides changes nothing (test C5).
  Unknown-family keys never link.
* `consolidate/classify.py`: inside a connected entry, every rule item is compared with every panel item.
  `incompatible` is checked on families only, not targets.

**Open question.** Because the entry is a connected component, a wildcard can pull items with different
targets into one entry, and `classify.conflicts` then compares all of them pairwise. Example: `DM_RANGE_A1C`
(`(test, *)`) links to a panel `repeat_test ldl_c`; a rule on `ldl_c` links that entry to a panel `no_action ldl_c`
through the incompatible pair `none`/`test`. Inside the entry, `DM_RANGE_A1C` vs `no_action ldl_c` is then
reported as `incompatible`, although the vocabulary comment in `config/vocab/action_families.yaml` says
incompatibility is "on the same target". The result is still symmetric and drops nothing (C4, C5), but it can
create a conflict the final loop has to route. Options for the human:

1. Read `*` as notes.md does ("no specific test"): `(family, *)` matches only panel items with no target.
2. Keep the wildcard for linking but compare `incompatible` only between items whose targets match (or where one
   side is `*`).
3. Keep the spec as written and accept the extra conflicts.

The rules team should also confirm `*` never means "any test" (ADR P2-001, open question 3).

**Deferred (owner, 2026-12-08; VibeCoded PR-014).** This is rules-related, and nothing rules-related changes for
now (the owner's decision of 2026-12-07; see ADR P2-011 and P2-001). Consolidation keeps the spec reading described
above, so option 3 is what runs: a `(family, *)` rule item links to any panel item of the same family, and the
occasional extra `incompatible` conflict this creates is accepted and routed by the final loop. Tests C4 and C5
still hold (symmetric, nothing dropped).
