# rules/: Clinical rule table

**Owner:** Bioinfo 1 · **Critical dependency:** everyone builds against `rule_table.csv`

## Goal

A table of guideline-sourced rules. Each rule says: *if biomarker X crosses threshold T (under condition C), flag finding F, suggest action A, and retest in N days*, with a citation that points to a specific guideline section.

## Files

| File | Purpose |
|---|---|
| `rule_table.csv` | The rule table (schema in the root README §5.1 and `../schemas/rule_table.schema.md`) |
| `guidelines.md` | The guidelines we chose, why we chose them, and links to the PDFs |
| `notes.md` | Judgment calls, conflicts between guidelines, and how each was resolved |

## Tasks

- [ ] **(by 11:30)** Choose 3–5 guidelines. Suggested starting points:
  - 2018 AHA/ACC Guideline on the Management of Blood Cholesterol (Grundy et al., *Circulation* 2019): LDL thresholds and risk-enhancing factors (Lp(a), ApoB, hs-CRP, TG)
  - ADA *Standards of Care in Diabetes* (current year), section 2: HbA1c / fasting glucose cut-offs, confirmation testing, rescreening intervals
  - 2019 ACC/AHA Guideline on the Primary Prevention of CVD
  - 2019 ESC/EAS Dyslipidaemia Guidelines and the 2022 EAS Lp(a) consensus statement
  - NCEP ATP III / harmonized metabolic syndrome criteria (HDL, TG)
- [ ] **(by 11:30)** Agree on the schema with CS 1 and ML, and freeze the column names.
- [ ] **(by 1:00)** Write ≥10 draft rules covering all 9 biomarkers (some markers need several tiers, e.g. TG 150 / 500 / 1000).
- [ ] **(by 2:30)** Check every threshold against the source PDF, fill in `guideline_section`, `cor`, `loe`, and set `status = verified`.
- [ ] Write `patient_text` in plain language (around an 8th-grade reading level) with no diagnostic wording: use "discuss," "ask about," and "retest."
- [ ] Record the overlaps (e.g., LDL ≥ 190 and TC ≥ 240 both fire). Decide which action is primary and note it in `notes.md`.
- [ ] Give ML the list of rules that the NHANES variables can evaluate.

## Rules of thumb

- **No diagnosis words** in `action` or `patient_text`. Avoid "you have…" and "diagnosed with…".
- A single lab value is never a diagnosis. Where the guideline asks for confirmation (e.g., ADA repeat testing), make the action "repeat test to confirm."
- Lp(a): keep separate rules for mg/dL and nmol/L, and do **not** convert between them.
- hs-CRP > 10 mg/L usually reflects acute inflammation. Make the action "repeat when well," not a CV-risk flag.
- If you are unsure of a threshold, leave the rule as `draft`. Draft rules don't ship.

## Definition of done

Every row is `verified`, every row has a citation URL/DOI and a section, and the backend loads the CSV without errors.
