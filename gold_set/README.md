# gold_set/: Hand-labeled test cases

**Owner:** Bioinfo 2 (labels) · ML (scoring)

## Goal

25 patient panels, each with the **expected** follow-up actions written by hand from the guidelines before anyone sees the engine's output.

## Files

| File | Purpose |
|---|---|
| `cases.jsonl` | One case per line: `{case_id, panel, expected: {rule_ids[], top_priority, earliest_retest_days}, labeler, notes}` |
| `case_template.json` | Template |

## Case mix

| Type | # | Examples |
|---|---|---|
| Undiagnosed, diabetes range | 4 | Both A1c and FPG high; A1c only; FPG only; discordant |
| Prediabetes | 5 | A1c 5.7 exactly; FPG 100 exactly; prediabetes + BMI 36 + age 50 (metformin rule) |
| Normal, screening eligibility | 4 | Age 30 BMI 22 (no rescreen); age 40 normal (3-yr); Asian BMI 24 (ADA yes / USPSTF no) |
| Known diabetes | 6 | A1c 6.8 (at goal); A1c 8.4; UACR 45; eGFR 52; LDL 110 at age 55; BP 142/88 |
| Safety | 2 | A1c 11.2; FPG 320 |
| Tricky inputs | 4 | Missing FPG; glucose in mmol/L; non-fasting panel (ignore FPG rules); pregnant (out of scope → refuse) |

Include the 3 demo patients from `demo/`.

## Labeling protocol

1. Use only the guideline documents (rules/guidelines.md). Don't look at the engine's output.
2. Have a second person label ~5 cases independently and record any disagreements. Disagreement between us is itself evidence for the "Graders" problem, so put it in the pitch.
3. Don't edit a label after seeing the engine's output. Put the disagreement in `notes` instead.

## Definition of done

≥ 20 cases by 2:30 and 25 by 4:30.
