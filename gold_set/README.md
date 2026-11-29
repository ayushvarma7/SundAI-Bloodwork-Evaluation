# gold_set/: Hand-labeled test cases

**Owner:** Bioinfo 2 (labels) · ML (scoring)

## Goal

A set of 20–30 patient panels, each with the **expected** follow-up actions written by hand from the guidelines, without looking at the engine's output. We score the system against it.

## Files

| File | Purpose |
|---|---|
| `cases.jsonl` | One case per line: `{case_id, panel, expected: {rule_ids[], top_priority, retest_days}, notes}` |
| `case_template.json` | Template for a new case |

## Case mix (aim for)

| Type | # | Examples |
|---|---|---|
| Clearly high-risk | 5 | LDL 210; TG 900; HbA1c 7.8 |
| Borderline / at threshold | 8 | LDL 189 vs 190; HbA1c 5.7 exactly; HDL 40 in a man vs a woman |
| Normal | 4 | All values in range → routine retest only |
| Multi-flag | 4 | High LDL + high Lp(a) + high ApoB → merged actions |
| Tricky inputs | 4 | Missing values, mmol/L units, hs-CRP > 10, Lp(a) in nmol/L |

Include the 3 demo patients from `demo/`.

## Labeling protocol

1. Read the panel. Using only the guideline documents, write down the expected rule IDs, the top priority, and the retest interval.
2. If possible, have a second person label 5 of the cases on their own and record where you disagreed. Disagreement between labelers is itself evidence for the "Graders" problem.
3. Don't edit a label after you've seen the engine's output. If you think a label was wrong, record that in `notes`.

## Definition of done

≥20 cases committed by 2:30 and ≥25 by 4:30.
