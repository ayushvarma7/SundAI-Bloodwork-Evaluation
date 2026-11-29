# ADR P2-007: Biological variation source, and percent change on source units

Status: accepted, source to be upgraded · 2026-11-29 · designdoc2 P2-3 (biovariation table, W6), P2-5 (baseline)

## 1. Source of the CV values

**Found.** P2-3 says `config/biovariation.csv` values "must come from a cited source such as the EFLM Biological
Variation Database". The EFLM database could not be read during the build, so its values were not used.

**Decided.** All 15 rows (`c.hba1c, c.glucose, c.ldl_c, c.hdl_c, c.total_cholesterol, c.triglycerides,
c.creatinine, c.alt, c.ast, c.ck, c.ferritin, c.hemoglobin, c.platelets, c.wbc, c.hs_crp`) come from the Westgard
QC "Desirable Biological Variation Database" (the Ricos et al. 2014 update),
`https://www.westgard.com/biodatabase1.htm`, read 2026-11-29. Each row's `source` column says so and names the
analyte as the table lists it (for example "B-Hemoglobin A1c", "P-Glucose", "S-LDL cholesterol"). Every concept id
exists in the Part 1 registry.

* `cv_i` = within-subject biological variation (CVI) from that table.
* `cv_a` = the table's **desirable imprecision specification**, which is about half of CVI (for example ALT 19.4 /
  9.7). It is a quality goal, not the measured imprecision of any lab that produced the patient's results.

**Consequences.**
* RCV = sqrt(2) × z × sqrt(cv_a² + cv_i²) (`context/biovariation.py`). Using the desirable spec for cv_a assumes
  every lab meets it; a lab with worse imprecision makes the true RCV larger, so some "beyond own variation"
  flags would be noise.
* The Ricos table is older than EFLM's meta-analysed estimates, and some CVI values differ. When EFLM is
  readable, replace the rows and their `source`; the config hash changes, so snapshots and cache keys change too.

## 2. Percent change on source units

**Found.** Part 1 stores each measurement in the concept's canonical unit and keeps `original_value` and
`original_unit`. For HbA1c the canonical unit is mmol/mol, and the conversion from % (NGSP) is affine
(mmol/mol = 10.929 × (% − 2.15), `src/accum/units.py`), not proportional. A percent change computed on mmol/mol is
not the percent change on %: from 7.0 % to 7.4 % is +5.7 % in % but +8.2 % in mmol/mol. The Ricos CVI for HbA1c (1.9 %) is on the
% scale, so comparing against it in mmol/mol inflates changes.

**Decided.** `src/act/llm_track/baseline.py` `_values`: when every value in a concept's series has the same,
non-empty `original_unit`, the RCV comparison uses the `original_value`s. Otherwise it falls back to the canonical
`value`s. For proportional conversions (mg/dL vs mmol/L for glucose or lipids) the two give the same percentage,
so the choice only matters for affine ones.

**Consequences.**
* A series that mixes % and mmol/mol for HbA1c falls back to mmol/mol, where the % CVI does not strictly apply.
* A series reported only in mmol/mol uses mmol/mol values against a CVI measured on the % scale.
* A proper fix would convert affine units to the scale the CV was measured on (a `cv_unit` column in
  `biovariation.csv`). Not done.
