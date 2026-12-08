# ADR P2-003: Concept ids follow the Part 1 registry, not the design doc's names

Status: accepted · 2026-11-29 · designdoc2 5.7, 5.11, P2-2; Part 1 principle P8

**Found.** designdoc2 uses concept ids that do not exist in the Part 1 registry
(`src/accum/registry/seed/concepts.yaml`):

| designdoc2 | Part 1 registry |
|---|---|
| `c.glucose_fasting`, `c.glucose_random` | one concept, `c.glucose`, with a `fasting: boolean?` field in its value type |
| `c.ldl` | `c.ldl_c` |
| `c.hdl` | `c.hdl_c` |
| `c.egfr` | none. Derived values are not stored in Part 1 (P8); a test asserts `reg.get("c.egfr") is None` and `reg.get("c.bmi") is None` |

**Decided.** Part 2 configuration uses the registry's ids. Nothing is added to Part 1 to match the doc's names.

* `config/variables.yaml` (and the fixture copy in `tests/fixtures/part2/variables.yaml`):
  `fpg` is `c.glucose` with `where: {fasting: true}`, 365 days; `rpg` is `c.glucose` with
  `where: {fasting: false}`, 30 days; `ldl` is `c.ldl_c`. `egfr` (`egfr_ckd_epi_2021`) and `bmi` are derived
  from creatinine/age/sex and weight/height, with `status: needs_signoff`.
* `config/vocab/target_aliases.yaml`: `fasting_glucose` and `random_glucose` both map to `c.glucose` (rule
  variables `fpg`, `rpg`), `ldl_c` to `c.ldl_c`, `hdl_c` to `c.hdl_c`. The doc's spellings stay as aliases
  (`glucose_fasting`, `glucose_random`, `ldl`, `hdl`), so targets written either way normalize to one name.
* `config/triage.yaml` `cardiometabolic_concepts`: `[c.hba1c, c.glucose, c.ldl_c, c.triglycerides, c.hdl_c,
  c.uacr]`. The doc's list has `c.egfr`; it is dropped because no fact carries that concept. The concept-level
  list cannot tell fasting from random glucose, so any out-of-range or changing glucose counts.

**Consequences.**
* The variable builder (`src/act/rules_adapter/variables.py`) reads the fact's `attributes.fasting`. A glucose
  fact with no `fasting` attribute matches neither `fpg` nor `rpg`.
* eGFR never raises `cardiometabolic_signal` on its own. A low eGFR still reaches the rules through `egfr`.
* If Part 1 later splits glucose or adds derived concepts, update `variables.yaml`, `target_aliases.yaml` and
  `triage.yaml` together. V7 checks that every unit in `variables.yaml` converts from the concept's canonical unit.
