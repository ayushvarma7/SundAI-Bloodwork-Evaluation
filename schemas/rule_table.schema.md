# Rule table schema (`rules/rule_table.csv`)

| Column | Required | Type | Notes |
|---|---|---|---|
| `rule_id` | ✅ | string | Stable and unique, e.g. `LDL_190`. Never rename one after 11:30 |
| `biomarker` | ✅ | enum | See `README.md` |
| `operator` | ✅ | `>=` `>` `<` `<=` `between` | `between` is inclusive on both ends |
| `threshold` | ✅ | number | In `unit` |
| `threshold_high` | for `between` | number | |
| `unit` | ✅ | string | Canonical: `mg/dL`, `%`, `mg/L`, `nmol/L` (Lp(a) only) |
| `condition` | | expression | Uses only `age`, `sex`, `on_lipid_meds`, `has_diabetes`, e.g. `sex == "F" and age >= 20` |
| `finding` | ✅ | string | Short clinical label, not a diagnosis |
| `action` | ✅ | string | Clinician phrasing: "evaluate," "discuss," "repeat" |
| `patient_text` | ✅ | string | Plain language, no diagnostic wording |
| `priority` | ✅ | enum | `urgent` `high` `moderate` `routine` |
| `retest_days` | ✅ | int | Days from the panel date |
| `guideline` | ✅ | string | Short name + year |
| `guideline_section` | ✅ for verified | string | |
| `cor` | | string | Class of recommendation (I, IIa, IIb, III) |
| `loe` | | string | Level of evidence (A, B-R, B-NR, C-LD, C-EO) |
| `citation_url` | ✅ | URL/DOI | |
| `pmids` | | `;`-separated | Filled in by Bioinfo 2 |
| `status` | ✅ | `draft` / `verified` | Only verified rules ship |
