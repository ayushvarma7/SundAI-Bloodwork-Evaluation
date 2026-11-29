# Data sources

## Human-subjects data: NHANES 2017–March 2020 pre-pandemic (`P_` files)

NHANES is a nationally representative survey of the US civilian, non-institutionalized population run by CDC's National Center for Health Statistics. Participants give informed consent and the protocol is approved by the NCHS Research Ethics Review Board. The data are public and de-identified. We use adults ≥ 18 and exclude pregnancy (`RIDEXPRG == 1`).

| Table | Variables we use | CDC codebook |
|---|---|---|
| `P_DEMO` | age, sex, `RIDRETH3`, `RIDEXPRG`, `WTMECPRP`, `SDMVPSU`, `SDMVSTRA` | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_DEMO.htm |
| `P_GHB` | HbA1c `LBXGH` | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_GHB.htm |
| `P_GLU` | fasting glucose `LBXGLU`, `WTSAFPRP` | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_GLU.htm |
| `P_TRIGLY`, `P_HDL`, `P_TCHOL` | LDL, TG, HDL, total cholesterol | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_TRIGLY.htm |
| `P_ALB_CR` | urine albumin/creatinine `URDACT` | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_ALB_CR.htm |
| `P_BIOPRO` | serum creatinine `LBXSCR` (→ eGFR), AST `LBXSASSI`, ALT `LBXSATSI`, non-fasting glucose `LBXSGL` | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_BIOPRO.htm |
| `P_CBC` | hemoglobin `LBXHGB`, platelets `LBXPLTSI` (→ FIB-4, A1c reliability) | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_CBC.htm |
| `P_BMX` | BMI, waist | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_BMX.htm |
| `P_BPXO` | oscillometric BP, 3 readings | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_BPXO.htm |
| `P_SMQ` | smoking (`SMQ020`, `SMQ040`) ✓ | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_SMQ.htm |
| `P_MCQ` | family history `MCQ300C`, CVD `MCQ160C/D/E/F` ✓ | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_MCQ.htm |
| `P_DIQ` | `DIQ010`, `DIQ160`, `DIQ291` (A1c goal) ✓ | https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_DIQ.htm |

✓ = codebook read and code labels confirmed on 2026-11-29 (`DIQ291`: 1 <6, 2 <7, 3 <8, 4 <9, 5 <10, 6 provider did not specify goal, 77 refused, 99 don't know). The other links follow the same CDC URL pattern.

**How we got it**
- Base table (9,693 adults × 83): https://github.com/sergeicu/lab-action-datasets (`scripts/build_nhanes_2017_2020.py`) → `data/processed/nhanes_dm.parquet`
- Extra tables: CSV mirror https://github.com/deepayan/nhanes-snapshot (`data/<TABLE>.csv.xz`), merged by `ml/build_nhanes_diabetes.py`
- Survey weighting guidance: https://wwwn.cdc.gov/nchs/nhanes/tutorials/
- Overview report: Stierman B et al. *National Health and Nutrition Examination Survey 2017–March 2020 Prepandemic Data Files*. National Health Statistics Reports No. 158 (2021).

**Limitations to state:** single blood draw per person (lab-defined, not diagnoses); self-reported diagnoses and goals; fasting subsample is smaller (~4.4k with a valid fasting weight).

## Guidelines (rule thresholds)

| Guideline | Link |
|---|---|
| ADA Standards of Care in Diabetes 2026, *Diabetes Care* 49(Suppl 1); §2 doi:10.2337/dc26-S002 | https://pmc.ncbi.nlm.nih.gov/articles/PMC12690183 |
| USPSTF 2021, Screening for Prediabetes and Type 2 Diabetes (PMID 34427594) | https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/screening-for-prediabetes-and-type-2-diabetes |
| KDIGO 2022 Clinical Practice Guideline for Diabetes Management in CKD | https://kdigo.org/guidelines/diabetes-ckd/ |
| Harmonized metabolic syndrome criteria, Alberti 2009 (PMID 19805654) | https://doi.org/10.1161/CIRCULATIONAHA.109.192644 |
| 2018 AHA/ACC Cholesterol Guideline | https://doi.org/10.1161/CIR.0000000000000625 |
| CKD-EPI 2021 eGFR equation, Inker 2021 (PMID 34554658); LOINC 98979-8 | https://loinc.org/98979-8 |
| AASLD 2023 Practice Guidance on fatty liver disease, Rinella 2023 (PMID 36727674); FIB-4 cut-offs 1.3 / 2.67 | https://doi.org/10.1097/HEP.0000000000000323 |

## Quality measures (how health systems use the same checks)

| Measure | Matches rule | Link |
|---|---|---|
| HEDIS KED: eGFR + uACR yearly in adults 18–85 with diabetes | `DM_KIDNEY_ANNUAL` | https://www.ncqa.org/hedis/measures/kidney-health-evaluation-for-patients-with-diabetes/ |
| HEDIS GSD: most recent glycemic status <8% / >9% | `DM_A1C_*` | https://www.ncqa.org/report-cards/health-plans/state-of-health-care-quality-report/glycemic-status-assessment-for-patients-with-diabetes-gsd/ |
