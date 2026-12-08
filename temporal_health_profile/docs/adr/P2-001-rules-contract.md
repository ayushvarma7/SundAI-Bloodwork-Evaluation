# ADR P2-001: The contract with the rules track

Status: accepted · 2026-11-29 · designdoc2 section 5.1, P2-0 (X1–X4), P2-1 (CF1–CF5), P2-2 (V1–V7)

Part 2 consumes the rules track and never changes it. This ADR records what the rules team's code actually
offers, how Part 2 calls it, and what is still open. It replaces the earlier version of this decision, which bound
Part 2 to a stand-in (`src/rules_track_standin`) because the real rules track was not in the repository yet.

## 1. What was found

The rules track lives at the repository root, outside `temporal_health_profile/`:

| File | What it gives us |
|---|---|
| `backend/app/guideline/rules.py` | `load_rules() -> tuple[Rule, ...]`, `Rule` (frozen dataclass) with `to_dict()` and `citations()` |
| `backend/app/guideline/safe_expr.py` | `names_in(src)`, `compile_expr(src)`, `evaluate(src, env)`, `ExprError(ValueError)` |
| `backend/app/guideline/engine.py` | `evaluate_rules(env) -> [(Rule, finding)]`, plus `plan(panel)` and `compare_screening(panel)` |
| `backend/app/guideline/normalizer.py` | `normalize(panel) -> (env, warnings)`: builds the env from a flat lab panel |
| `rules/rule_table.csv`, `rules/action_vocab.csv` | 30 rules; `schemas/rule_table.schema.md` documents the table |

`backend/` has no `__init__.py` (namespace package) and `backend/app/__init__.py` is only a docstring, so
importing `backend.app.guideline.*` needs the repository root on `sys.path`. `api.py` imports FastAPI and is
never imported by Part 2.

### 1.1 Loader entry point

`rules.load_rules()` **takes no path**. It reads the module global `RULES_DIR` (env var `RULES_DIR`, default
`<repo>/rules`) and is `@lru_cache(maxsize=1)`. It reads two files:

* `rule_table.csv`, 11 columns: `rule_id, pathway, trigger_expr, action_text_doctor, action_text_patient, priority,
  retest_days, source, section, evidence_grade, team_judgment`.
* `action_vocab.csv`: `rule_id, action_types, tests` (`|`-separated). A rule without a vocab row gets empty
  `action_types` and `tests`.

It validates: duplicate `rule_id`, `priority` in urgent/high/moderate/routine, `pathway` in `A`/`B`/`any`,
non-empty `source` and `section`, `trigger_expr` compiles through the whitelist. `retest_days` must be an integer.
`to_dict()` returns the 13 dataclass fields (lists for `action_types`/`tests`) plus `citations`: one
`{source, section, evidence_grade, url}` per `;`-separated source, with `url` looked up by substring in
`SOURCE_URLS` (ADA, USPSTF, KDIGO, AHA/ACC, Alberti), otherwise `null`. This matches section 5.1 exactly, so
`tests/fixtures/part2/rules/rule.schema.json` needed no change. The rules team has no `schemas/rule.schema.json`;
we ask them to adopt ours (open question 1).

### 1.2 Evaluation entry point

`engine.evaluate_rules(env)` exists and is reusable. It iterates `load_rules()` itself (so it evaluates whatever
table `RULES_DIR` points at, not a list we pass), skips rules whose `pathway` is not `"any"` or `env["pathway"]`,
evaluates `trigger_expr` with `safe_expr.evaluate`, and returns `(Rule, finding)` pairs.
`safe_expr.evaluate` **raises `ExprError` for any referenced name missing from `env`**. Their normalizer always
builds the full env, with every lab `None` when absent and every boolean context flag `False` by default.

Null semantics (theirs): any comparison involving `None` is false; `missing(x)` is `x is None`; `not None` is
**true**.

### 1.3 Does the rules track build variables from a patient record?

Yes, but from a flat **panel** (`normalizer.normalize`: one panel date, labs with units, BP lists, self-reported
flags), not from a longitudinal record. Part 2 cannot reuse it directly (it has no windows, no same-draw
semantics, no provenance). Decision: Part 2 keeps feeding the engine from `config/variables.yaml` (P2-2), and
mirrors their definitions where it maps a variable (table in 1.5).

### 1.4 Units expected per variable

From `schemas/rule_table.schema.md` and the `LABS` table in `normalizer.py` (canonical units), against Part 2's
`config/variables.yaml`:

| Variable | Rules track unit | Part 2 `variables.yaml` | Same? |
|---|---|---|---|
| `hba1c` | % | `%` (c.hba1c) | yes |
| `fpg` | mg/dL | `mg/dL` (c.glucose, fasting) | yes |
| `rpg` | mg/dL (normalizer only; not in the schema doc) | `mg/dL` (c.glucose, non-fasting, 30 d) | yes |
| `ldl`, `tg` | mg/dL | `mg/dL` | yes |
| `hdl`, `tc` | mg/dL | not mapped (no rule references them directly) | n/a |
| `uacr` | mg/g | `mg/g` | yes |
| `creatinine` | mg/dL | used only inside the `egfr` derivation, in mg/dL | yes |
| `egfr` | mL/min/1.73 m², CKD-EPI 2021 race-free | `mL/min/{1.73_m2}`, CKD-EPI 2021 race-free (same coefficients) | yes |
| `sbp`, `dbp` | mmHg, **mean** of the panel's readings | `mm[Hg]` (UCUM for mmHg), **latest** reading in 180 d | unit yes; aggregation differs (open question 4) |
| `bmi` | kg/m² (given in the panel) | `kg/m2`, derived from weight and height | yes |
| `age` | years | years (`age_years`) | yes |
| `waist` | cm | not mapped | n/a |
| `ast`, `alt` | U/L | only inside `fib4` (and the fixture-only `alt`) | yes |
| `platelets` | 10^3/µL | only inside `fib4` | yes |
| `hemoglobin` | g/dL | not mapped (only feeds `anemia`) | n/a |

V7 enforces that every unit in `variables.yaml` has a conversion path from Part 1's canonical unit.

### 1.5 Derived variables: who defines them, and what Part 2 maps

All composites are defined by the rules team in `normalizer.normalize` (documented in `rules/notes.md`, "Engine
conventions"). The production table references 24 names: `age, anemia, asian, bmi, cv_risk_factor, cvd_history,
dbp, egfr, fib4, fpg, glycemia_normal, has_diabetes, hba1c, hdl_low, hypo_risk_meds, ldl, on_statin, prediabetes,
risk_factor, rpg, sbp, tg, uacr, waist_high`.

| Variable | Their definition (`normalizer.py`) | Part 2 |
|---|---|---|
| `fib4` | `age × AST / (platelets × √ALT)`, rounded 2; `None` if any input missing | **mapped**, same formula, but all three labs from one draw (`same_draw: true`); `needs_signoff` |
| `has_diabetes` | `bool(panel["has_diabetes"])`, a self-reported flag | **mapped**, `from_facts`: a present diabetes condition, a reported "told diabetes", or a clinician assessment; `needs_signoff` |
| `egfr` | CKD-EPI 2021 | **mapped**, same equation |
| `prediabetes` | (A1c 5.7–6.4 or FPG 100–125) and neither in the diabetes range | **not mapped** |
| `glycemia_normal` | ≥ 1 glycemic test present and every present test below the prediabetes range | **not mapped** |
| `risk_factor` | family history, CVD history, HTN history or mean BP ≥ 130/80, HDL < 35, TG > 250 | **not mapped** |
| `cv_risk_factor` | CVD history, HTN history or mean BP ≥ 130/80, smoker, UACR ≥ 30, eGFR < 60, LDL ≥ 100 | **not mapped** |
| `hdl_low` | HDL < 40 (M) / < 50 (F) | **not mapped** |
| `waist_high` | waist ≥ 102 cm (M) / ≥ 88 cm (F) | **not mapped** |
| `anemia` | Hb < 13.0 (M) / < 12.0 (F) g/dL (WHO); `False` if Hb missing | **not mapped** |
| `hypo_risk_meds` | `on_insulin or on_sulfonylurea` | **not mapped** |
| `on_statin`, `cvd_history` | panel flags, default `False` | **not mapped** |

Unmapped names make their rules unable to fire in Part 2 (section 2.3), and `load_config()` says so at startup.
Production warnings today (18, all expected):

```
rule PRE_METFORMIN can never fire: variable prediabetes unmapped
rule NORMAL_RESCREEN can never fire: variable glycemia_normal unmapped
rule NORMAL_RESCREEN can never fire: variable risk_factor unmapped
rule SCREEN_ORDER can never fire: variable risk_factor unmapped
rule DM_A1C_AT_GOAL can never fire: variable hypo_risk_meds unmapped
rule DM_OVERTREATMENT can never fire: variable hypo_risk_meds unmapped
rule DM_STATIN_START can never fire: variable cvd_history unmapped
rule DM_STATIN_START can never fire: variable on_statin unmapped
rule DM_STATIN_ASCVD can never fire: variable cvd_history unmapped
rule DM_STATIN_ASCVD can never fire: variable on_statin unmapped
rule DM_STATIN_INTENSIFY can never fire: variable cv_risk_factor unmapped
rule DM_STATIN_INTENSIFY can never fire: variable cvd_history unmapped
rule DM_STATIN_INTENSIFY can never fire: variable on_statin unmapped
rule LIVER_FIB4_INDET can never fire: variable prediabetes unmapped
rule LIVER_FIB4_HIGH can never fire: variable prediabetes unmapped
rule A1C_RELIABILITY can never fire: variable anemia unmapped
rule METSYN can never fire: variable hdl_low unmapped
rule METSYN can never fire: variable waist_high unmapped
```

That is 12 of 30 rules. The remaining 18 (including `GLY_SAFETY`, the `DM_RANGE_*` family, `LDL_SEVERE`,
`TG_SEVERE`, the kidney and BP rules) can fire.

**Deferred (owner, 2026-12-07; VibeCoded PR-011).** Nothing rules-related changes for now: the rules track is
meant to be messy. The 12 rules stay unable to fire in Part 2. Their composite variables stay unmapped in
`config/variables.yaml`, and `load_config()` keeps warning at startup. The `*` question (open question 3 below,
and ADR P2-002) was deferred too, on 2026-12-08 (VibeCoded PR-014). The other open questions below are unchanged.

### 1.6 Meaning of `pathway`

`schemas/rule_table.schema.md`: **A = no known diabetes, B = known diabetes**, `any` = both. Their engine
enforces it: `normalize` sets `env["pathway"] = "B" if has_diabetes else "A"` and `evaluate_rules` skips rules
whose pathway is neither `any` nor that value. Part 2 code still has no logic of its own on `pathway` (section
5.1); it is displayed and stored, and the filtering happens inside their engine.

### 1.7 Meaning of `*` in `tests`

`rules/notes.md`, companion files: "`|`-separated, `*` = test optional". The engine's `Rule.merge_key` uses the
first `action_type` and the first test that is **not** `*`. So `hba1c|fasting_glucose|*` means "these tests, or
the action may be done without a specific test". Consolidation should treat `*` as "matches an item with no
target", not as "matches any test" (see open question 3).

### 1.8 Urgent rules

There is one: **`GLY_SAFETY`** (`hba1c > 10 or fpg >= 300 or rpg >= 300`, pathway `any`, priority `urgent`,
7 days, `action_types = urgent_contact`, no tests). It is team judgment ("ADA §9 threshold adapted"). There are
no symptom-based urgent rules: the table is lab-only. Part 2 raises an alert for every fired rule with
`priority == "urgent"` (P2-2 `urgent.py`), so `GLY_SAFETY` raises one in production (tested in
`test_v5_real_rules_urgent_rule_fires_through_adapter`). `urgent_contact` and 14 other real action types are not
yet in `config/vocab/action_families.yaml`; they load with family `unknown` and a vocabulary-queue entry (CF3).

## 2. What was decided

### 2.1 A thin shim, not a second evaluator

`src/act/rules_track_shim.py` adapts their functions to the four binding signatures. It adds no rule logic.

| Binding | Shim | Calls |
|---|---|---|
| `loader (rules_dir)` | `load_rules` | their `rules.load_rules()` |
| `evaluator (rules, variables)` | `evaluate` | their `engine.evaluate_rules(env)` |
| `checker (expr)` | `check` | their `safe_expr.names_in` |
| `checker_error` | `CheckError` | their `safe_expr.ExprError` |

* **No path argument.** Under one process-wide lock, the shim sets `rules.RULES_DIR = Path(rules_dir)`, calls
  `load_rules.cache_clear()`, calls `load_rules()`, then restores the old `RULES_DIR` and clears the cache again.
  It returns a `list` subclass carrying `.rules_dir`, so the evaluator knows which table to point at. Their
  module is left exactly as it was (tested). We did not use the `RULES_DIR` env var: it is read once at import.
* **Full env + pathway.** The evaluator builds every name referenced by any rule in that table (via `names_in`)
  defaulting to `None`, overlays Part 2's variables, sets `pathway` exactly as `normalize` does, and calls
  `evaluate_rules`. It returns the fired `Rule` objects, restricted to the `rule_id`s passed in.
* `config/rules_track.yaml`: `rules_dir: ../rules` (relative paths resolve against the project root,
  `temporal_health_profile/`), `protected_paths: [../backend/app/guideline, ../rules]`.

### 2.2 Why `None`, not `False`, for absent booleans

Their normalizer defaults boolean context to `False` because a panel without the flag means "the patient did not
tick it". Part 2 builds variables from a record, where an absent fact means "unknown". `None` is their own
convention for unknown labs. For the booleans Part 2 maps (`has_diabetes`), the builder emits `False` explicitly
when no evidence exists, matching their default.

### 2.3 Rules that use an unmapped variable never fire

The shim drops any fired rule that references a name absent from Part 2's `variables`. The variable builder emits
every mapped variable (with value `None` when missing), so an absent name means **unmapped**: Part 2 has no way to
know it. Without this, `None` defaults would make negations true and, for example, `DM_STATIN_START`
(`40 <= age <= 75 and not on_statin and not cvd_history`) would fire for every 50-year-old with diabetes,
including people already on a statin. The exclusion makes the startup warning ("can never fire") literally true.
Test: `test_x3_negation_on_unmapped_variable_is_not_reported`.

### 2.4 Fixtures in their format

`tests/fixtures/part2/rules/rule_table.csv` (11 columns) and `action_vocab.csv` (`rule_id, action_types, tests`)
are now in the rules team's format and load through their loader (X1). The four non-diabetes test rules
(`GLY_URGENT_TEST`, `LIPID_HIGH_TEST`, `ALT_RECHECK_TEST`, `UNMAPPED_TEST`) use pathway `any`: their engine
filters by pathway, and SYN-007 (a healthy person without diabetes) must still get `ALT_RECHECK_TEST`. The two
`DM_RANGE_*` rules stay `A`, as in production.

### 2.5 Protected paths and the stand-in

X4 hashes `../backend/app/guideline` and `../rules` before and after the whole suite. The session hooks moved to
`tests/conftest.py`: pytest only calls `pytest_sessionstart` on conftests loaded before the session starts, so
the old hooks in `tests/part2/conftest.py` never ran and the X4 test failed with an empty hash.
`src/rules_track_standin` is no longer bound or protected (it is Part 2's own code). It is unused by default and
can be deleted once nothing refers to it.

## 3. Consequences

* Changing a threshold or adding a rule in `rules/` changes Part 2 on the next config load, with no Part 2 code
  change (dynamic enums: CF1, CF3).
* Their `load_rules` cache is cleared around each call, so a rules-team API running in the same process
  re-reads its own table on its next call. The lock serializes our calls; their own calls are not locked and
  could, in principle, run while our override is active. Part 2 does not run in their API process today.
* The shim depends on three private details: the module global `RULES_DIR`, `load_rules` being an `lru_cache`,
  and `evaluate_rules` reading `env["pathway"]`. If any of these change, X1–X3 fail.

## 4. Open questions for the rules team

1. **Schema.** Will you adopt `tests/fixtures/part2/rules/rule.schema.json` (13 fields + `citations`) as
   `schemas/rule.schema.json`?
2. **A path argument.** Could `load_rules(rules_dir=None)` and `evaluate_rules(env, rules=None)` take an optional
   table? The shim would then drop its `RULES_DIR` override.
3. **`*` in `tests`.** We read it as "test optional" (notes.md) and the merge key skips it. Confirm it never means
   "any test". *Deferred by the owner, 2026-12-08 (VibeCoded PR-014; see ADR P2-002).*
4. **Blood pressure.** Your `sbp`/`dbp` are the **mean** of a panel's readings; Part 2 uses the latest reading in
   180 days. Which do you intend for the rules?
5. **Composites.** Should Part 2 build `prediabetes`, `glycemia_normal`, `risk_factor`, `cv_risk_factor`,
   `hdl_low`, `waist_high`, `anemia`, `hypo_risk_meds` using your definitions, or would you expose a function
   (`composites(env) -> env`) we can call so the definitions stay yours? The second avoids two copies. Until then,
   12 rules cannot fire in Part 2.
6. **`has_diabetes`.** Yours is a self-reported flag. Ours is derived from conditions, "told diabetes" answers and
   clinician assessments. Is that the definition you want for pathway B?
7. **Unknown vs false.** For `on_statin`, `cvd_history`, `smoker`, etc., should a record with no information be
   treated as `False` (your panel default) or as unknown (no rule fires)? We chose unknown.
8. **Urgent rules.** `GLY_SAFETY` is the only urgent rule and is lab-only. Are symptom-based urgent rules planned?
9. **Rules without a vocab row** load with empty `action_types`. Should the loader reject them? Part 2's schema
   requires at least one action type.
