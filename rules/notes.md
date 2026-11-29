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

## Rule review changes (2026-11-29, approved by Mayank; Bioinfo 1 to verify against the ADA 2026 text)

| Change | Rule(s) | Why |
|---|---|---|
| Statin for ASCVD at any age, high priority | new `DM_STATIN_ASCVD`; `DM_STATIN_START` now excludes ASCVD | ADA §10: high-intensity statin for all ages with ASCVD; before, an 80-year-old with prior MI got no statin action |
| LDL goal < 55 with ASCVD | `DM_STATIN_INTENSIFY` | ADA §10 (since 2023): LDL < 55 mg/dL with ASCVD, < 70 with ≥ 1 risk factor |
| eGFR < 30 → nephrology referral | new `DM_EGFR_SEVERE`; `DM_EGFR` now 30–59 | ADA §11 / KDIGO: refer promptly below 30; review medication dosing |
| Repeat eGFR to confirm | `DM_EGFR` wording | CKD needs two values ≥ 3 months apart |
| Screening test when no glycemic lab | new `SCREEN_ORDER` | "Missing data is an action": eligible adults with no A1c/FPG got an empty plan |
| "If not done in the past 12 months" | `DM_KIDNEY_ANNUAL`, `DM_LIPID_ANNUAL` wording | A test missing from this panel may have been done elsewhere this year |

`retest_days` for the three new rules (30 d) is team judgment. Still open: UACR ≥ 300 escalation, A1c reliability caveat (anemia, hemoglobin variants, eGFR < 30), overtreatment caveat for age ≥ 65 at A1c < 7%, METSYN BP-on-treatment and Asian waist cut-offs, evidence grades, `PRE_METFORMIN` FPG/A1c criteria.

## Catalog review additions (2026-11-29, approved by Mayank; Bioinfo 1 to verify)

| Change | Rule(s) / field | Why |
|---|---|---|
| FIB-4 liver fibrosis screening | new `LIVER_FIB4_INDET` (1.3–2.67), `LIVER_FIB4_HIGH` (> 2.67); labs `ast`, `alt`, `platelets` | ADA §4 / AASLD 2023: screen adults with type 2 diabetes or prediabetes with FIB-4. NHANES: 41% of adults with diagnosed diabetes have FIB-4 ≥ 1.3 |
| A1c reliability caveat | new `A1C_RELIABILITY`; lab `hemoglobin` | Anemia (WHO Hb < 12 F / < 13 M) or eGFR < 30 can distort A1c. 14% of adults with diagnosed diabetes are anemic |
| Random glucose in the safety net | `GLY_SAFETY`; lab `random_glucose` | ADA §9's ≥ 300 mg/dL threshold is not fasting-only |
| Cystatin C to confirm eGFR | `DM_EGFR`, `DM_EGFR_SEVERE` wording | KDIGO: cystatin C when creatinine may mislead |

FIB-4 is restricted to age ≥ 35 (poorly validated in younger adults); some guidance uses 2.0 instead of 1.3 above age 65, which we do not model. Intervals for the new rules are team judgment. The panel schema gained 5 optional labs (schema was frozen at 11:30; additive, nothing removed).

## Gaps reported against the 5-rule draft (2026-11-29)

Tested on this 27-rule table: "at goal" (`DM_A1C_AT_GOAL`) and "fasting glucose alone" without diabetes (`DM_RANGE_FPG`) were already covered. Fixed:

| Gap | Fix |
|---|---|
| Age 77, A1c 5.6 on insulin + sulfonylurea was told "at goal, continue" | new `DM_OVERTREATMENT` (high, 30 d); `DM_A1C_AT_GOAL` excludes it; panel fields `on_insulin`, `on_sulfonylurea`. ADA §6/§13, Lipska 2015, ACCORD |
| LDL 208 not flagged (with or without diabetes) | new `LDL_SEVERE` (LDL ≥ 190, any pathway, high, 30 d). 2018 AHA/ACC; Khera 2016 |
| Known diabetes, glucose 160, no A1c: nothing | new `DM_A1C_MISSING` (moderate, 30 d) |

Thresholds: A1c < 6.5 at age ≥ 65 follows Lipska 2015's "tight control" definition; ADA individualizes goals, so the action asks to discuss, not to stop medicines. Intervals are team judgment.
