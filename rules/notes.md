# Rule notes: judgment calls and open items

Rows with `team_judgment = true` in `rule_table.csv` rely on a choice we made, not on a value stated in the source.

## Team judgment (from README §6)

- **Confirmation intervals (14 to 28 days)** for `DM_RANGE_*` and `DM_DISCORDANT`: ADA §2 says to repeat the test "without delay." We use 14 days when two tests are already above threshold (book a visit) and 21 days for a single repeat test.
- **Age ≥ 65 → goal < 8%** is a simplification of ADA §6/§13 individualized goals (healthy older adults < 7.0–7.5%; complex or intermediate health < 8.0%). We have no frailty data, so `DM_A1C_INDIVIDUALIZE` asks the patient to confirm their goal instead of asserting one. With age ≥ 65 and A1c 7.0–7.9, only `DM_A1C_INDIVIDUALIZE` fires; at ≥ 8, `DM_A1C_ABOVE_GOAL` fires.
- **`GLY_SAFETY`** is our safety net, not an ADA alert. ADA §9 uses A1c > 10% or glucose ≥ 300 mg/dL as a threshold for considering insulin. We reuse the threshold for "prompt clinical contact" and cite it as "adapted."
- **Order-missing-test intervals** (`DM_KIDNEY_ANNUAL`, `DM_LIPID_ANNUAL`: 30 days) and **`DM_BP` (30 days)**: ADA says annual / every visit; the 30-day "order it" window is ours.
- **`TG_SEVERE` (30 days)**: interval is ours.

## Engine conventions

- An A1c and a fasting glucose in the same panel are treated as the **same sample** (ADA §2: two different tests above threshold in the same sample confirm).
- `prediabetes` = (A1c 5.7–6.4 or FPG 100–125) and neither test in the diabetes range.
- `glycemia_normal` = at least one glycemic test present and every present test below the prediabetes range.
- `risk_factor` (ADA §2 screening, the ones we model): first-degree family history, CVD history, hypertension history or mean BP ≥ 130/80, HDL < 35, TG > 250. Not modeled: physical inactivity, PCOS, high-risk ethnicity beyond the Asian BMI cut-off.
- `cv_risk_factor` (ADA §10): CVD history, hypertension history or mean BP ≥ 130/80, current smoker, UACR ≥ 30, LDL ≥ 100 (team proxy), family history not used.
- `waist_high` (US cut-offs): ≥ 102 cm men, ≥ 88 cm women. `hdl_low`: < 40 men, < 50 women.
- No drug names or doses in action text. "Metformin for prevention" (ADA §3) is the only named drug.

## Open items for Bioinfo 1

- [ ] Fill `evidence_grade` from the ADA text (left blank where not verified).
- [ ] Confirm the ADA edition (2026 *Diabetes Care* supplement assumed).
- [ ] `PRE_METFORMIN`: ADA §3 says "especially" ages 25–59, BMI ≥ 35, higher FPG (≥ 110) / A1c (≥ 6.0), prior GDM. We fire on the age + BMI part only; decide whether to add the FPG/A1c part.
- [ ] `DM_STATIN_INTENSIFY`: confirm the ADA §10 high-intensity wording for ages 40–75 with ≥ 1 ASCVD risk factor (LDL goal < 70).

## ADA vs USPSTF screening (for the comparison panel)

| | ADA §2 | USPSTF 2021 |
|---|---|---|
| Age | Everyone ≥ 35 | 35–70 |
| Under 35 | BMI ≥ 25 (≥ 23 Asian American) **and** ≥ 1 risk factor | Not recommended (clinician may consider earlier for high-risk groups) |
| BMI requirement | Only for < 35 | Overweight or obesity (BMI ≥ 25) required |
| Normal result | Repeat at least every 3 years | Every 3 years may be reasonable |

## Companion files

- `action_vocab.csv`: rule → grader vocabulary (`action_types`, `tests`; `|`-separated, `*` = test optional). The first `action_type` + first `test` is the planner's merge key, so rules that share it (e.g. `PRE_A1C`, `PRE_FPG`, `METSYN` → lifestyle program) merge into one action at the earliest due date.
- `screening_criteria.csv`: ADA vs USPSTF eligibility expressions for `GET /compare/{patient}` and E1.
