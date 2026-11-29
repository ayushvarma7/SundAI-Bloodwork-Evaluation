# rules/: Diabetes rule table

**Owner:** Bioinfo 1 · **Critical dependency:** everyone builds against `rule_table.csv`

## Goal

A table of guideline-sourced rules for **prediabetes / type 2 diabetes detection and monitoring**. Each rule says: *if X crosses T (under condition C), flag F, suggest action A, retest in N days*, with a citation to a specific guideline section. The draft rule list is in the root README §6.

## Guidelines (verify editions)

| Guideline | Used for |
|---|---|
| **ADA Standards of Care in Diabetes** (current-year *Diabetes Care* supplement) | §2 diagnosis + screening, §3 prevention (DPP, metformin), §6 glycemic goals + A1c monitoring frequency, §9 when to escalate (A1c > 10%, glucose ≥ 300), §10 lipids/BP, §11 CKD |
| **USPSTF 2021**: Screening for Prediabetes and Type 2 Diabetes (*JAMA* 2021;326(8):736) | Screening eligibility, for the comparison with ADA |
| **KDIGO 2022** Diabetes Management in CKD | UACR / eGFR follow-up |
| **Harmonized metabolic syndrome criteria** (Alberti et al., *Circulation* 2009) | METSYN cluster rule |
| 2018 AHA/ACC Cholesterol Guideline | Severe TG / LDL context |

## Files

| File | Purpose |
|---|---|
| `rule_table.csv` | The rules (schema in `../schemas/rule_table.schema.md`) |
| `guidelines.md` | Full citations + links to the PDFs |
| `notes.md` | Judgment calls (e.g., "ADA says repeat 'without delay'; we chose 14–28 days"), ADA vs USPSTF differences |

## Tasks

- [ ] **(by 11:30)** Accept, edit, or cut the rule list in README §6, and freeze the `rule_id`s.
- [ ] **(by 1:00)** Every rule drafted in the CSV.
- [ ] **(by 2:30)** Every threshold checked against the source; fill in `guideline_section`, `evidence_grade` (ADA uses A/B/C/E), `citation_url`; set `status = verified`.
- [ ] Write the ADA vs USPSTF screening criteria side by side in `notes.md`. CS 2 needs this for the comparison panel.
- [ ] Label any interval that isn't stated in a guideline as `team judgment` in `notes.md`.

## Rules of thumb

- **No diagnosis words.** Use "in the diabetes range," "repeat to confirm," and "discuss," never "you have diabetes."
- ADA requires confirmation: a single abnormal result → "repeat test" unless two different tests in the **same sample** are both above threshold.
- Assume A1c is unreliable with anemia, hemoglobinopathies, or recent transfusion. Add a caveat to the doctor-view text.
- Race/ethnicity is used **only** for the ADA Asian-American BMI ≥ 23 screening cut-off. eGFR uses the race-free CKD-EPI 2021 equation.
- If you're unsure, keep the rule as `draft`. Draft rules don't ship.
