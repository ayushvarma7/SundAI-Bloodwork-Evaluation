# ADR P2-008: What "within one step" means when snapping retest intervals

Status: accepted · 2026-11-29 · designdoc2 P2-9 (verify), test P4

**Found.** P2-9: "Every `retest_days` is in `RETEST_DAYS`. Off-scale values snap to the nearest allowed value
**only if** within one step; otherwise it's an error." Test P4: "`retest_days: 60` with allowed values 30 and 84 is
an error, not a snap (it's more than one step from either)." The doc does not define a step. Read as "the gap to
the next allowed value", 60 would be within one step of both 30 and 84, which contradicts P4.

`RETEST_DAYS` is built at load time from a starting set `[7, 14, 21, 30, 84, 180, 365, 1095]` plus every
`retest_days` in the loaded rules. With the production rules it is `[7, 14, 21, 30, 84, 90, 180, 365, 1095]`.

**Decided.** `snap_retest(days, allowed)` in `src/act/llm_track/verify.py`:

* Find the nearest allowed value (ties go to the smaller one).
* Snap only if `|nearest − days| <= max(1, 0.1 × nearest)`, that is, within 10 % of the target value.
  Otherwise return `None`.
* `Verifier.verify`: a snapped item gets the new value and a note `"retest_days <old> snapped to <new>"`, no
  violation. An unsnappable value becomes a violation `bad_retest_days` with `fix: patch`, and the item keeps its
  original value (it is not silently changed).

Examples: 13 → 14; 85 → 84; 60 with `[30, 84]` → error (P4, `test_p4_retest_60_is_an_error_not_a_snap`);
200 → error (nearest 180, more than 18 away).

**Consequences.**
* The rule is relative, so it tolerates more slack on long intervals (± 36 days around 365) than on short ones
  (± 1 day around 7 and 14).
* Adding a rule with a new `retest_days` (CF1) adds a value to `RETEST_DAYS` and can change which values snap.
  With 90 in the production set, 88 snaps to 90, not 84.
* The docstring's example "90 → 84" holds only when 90 is not allowed (the fixture rules); in production 90 is
  allowed as is.
