# Rule table schema (`rules/rule_table.csv`)

| Column | Required | Type | Notes |
|---|---|---|---|
| `rule_id` | ✅ | string | Stable and unique, e.g. `DM_RANGE_A1C`. Never rename one after 11:30 |
| `pathway` | ✅ | `A` / `B` / `any` | A = no known diabetes, B = known diabetes |
| `biomarker` | ✅ | enum | See `README.md`; derived values (`egfr`, `sbp_mean`) are allowed |
| `operator` | ✅ | `>=` `>` `<` `<=` `between` | `between` is inclusive |
| `threshold` | ✅ | number | In `unit` |
| `threshold_high` | for `between` | number | |
| `unit` | ✅ | string | Canonical: `%`, `mg/dL`, `mg/g`, `mL/min/1.73m2`, `mmHg` |
| `condition` | | expression | Uses only `age`, `sex`, `bmi`, `race_ethnicity`, `has_diabetes`, `smoker`, and other biomarker values, e.g. `bmi >= 35 and age < 60` |
| `finding` | ✅ | string | Short label, not a diagnosis |
| `action` | ✅ | string | Clinician phrasing |
| `patient_text` | ✅ | string | Plain language |
| `priority` | ✅ | enum | `urgent` `high` `moderate` `routine` |
| `retest_days` | ✅ | int | |
| `guideline` | ✅ | string | |
| `guideline_section` | ✅ for verified | string | |
| `evidence_grade` | | string | ADA grade A / B / C / E (or USPSTF grade) |
| `citation_url` | ✅ | URL/DOI | |
| `pmids` | | `;`-separated | Bioinfo 2 |
| `status` | ✅ | `draft` / `verified` | Only verified rules ship |

Multi-marker rules (`DM_RANGE_BOTH`, `DM_DISCORDANT`, `METSYN`) put their logic in `condition` with `biomarker = composite`. The backend evaluates them in a small dedicated function.
