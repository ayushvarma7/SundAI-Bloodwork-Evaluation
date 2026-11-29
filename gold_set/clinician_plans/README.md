# Clinician plans (grader inputs + E5 labels)

Each `*.txt` is a free-text clinician plan for a demo patient. The matching `*.labels.json` is the hand-labeled extraction (same shape as `schemas/grade.schema.json` `$defs/extraction`, plus `patient`), used for E5 scoring and offline tests.

| Plan | Patient | What it should show |
|---|---|---|
| `patient_c_plan1_misses_kidney` | C | `DM_UACR` **missed** (no kidney confirmation) |
| `patient_c_plan2_12mo_a1c` | C | `DM_A1C_ABOVE_GOAL` **interval mismatch** (365 d vs 90 ± 22 d) |
