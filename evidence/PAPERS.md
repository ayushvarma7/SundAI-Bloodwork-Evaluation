# Papers behind each rule

55 references; every PMID checked against PubMed (NCBI E-utilities): title, journal, year and DOI come from the PubMed record, and `human_subjects` from the MeSH tag **Humans** (53 human-subject studies). Machine-readable: [`papers.csv`](papers.csv) and [`rule_pmids.json`](rule_pmids.json) (rule_id → PMIDs). Data sources: [`data_sources.md`](data_sources.md). Rebuild this file with `python evidence/build_papers_md.py`.

Papers support the *rationale* for a rule; thresholds come from the guideline cited in `rules/rule_table.csv` (ADA Standards of Care 2026, USPSTF 2021, KDIGO 2022, AASLD 2023).

## ADA Standards of Care 2026 (guideline sections)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| American Diabetes Association Professional Practice Committee (2025). *2. Diagnosis and Classification of Diabetes: Standards of Care in Diabetes-2026*. Diabetes Care | Guideline / recommendation | yes | ADA Standards of Care 2026 §2 (Diagnosis and Classification): source of the thresholds in these rules | [PMID 41358893](https://pubmed.ncbi.nlm.nih.gov/41358893/) · [DOI](https://doi.org/10.2337/dc26-S002) |
| American Diabetes Association Professional Practice Committee (2025). *3. Prevention or Delay of Diabetes and Associated Comorbidities: Standards of Care in Diabetes-2026*. Diabetes Care | Guideline / recommendation | yes | ADA Standards of Care 2026 §3 (Prevention or Delay): source of the thresholds in these rules | [PMID 41358891](https://pubmed.ncbi.nlm.nih.gov/41358891/) · [DOI](https://doi.org/10.2337/dc26-S003) |
| American Diabetes Association Professional Practice Committee (2025). *4. Comprehensive Medical Evaluation and Assessment of Comorbidities: Standards of Care in Diabetes-2026*. Diabetes Care | Guideline / recommendation | yes | ADA Standards of Care 2026 §4 (Comprehensive Medical Evaluation): source of the thresholds in these rules | [PMID 41358897](https://pubmed.ncbi.nlm.nih.gov/41358897/) · [DOI](https://doi.org/10.2337/dc26-S004) |
| American Diabetes Association Professional Practice Committee (2025). *6. Glycemic Goals, Hypoglycemia, and Hyperglycemic Crises: Standards of Care in Diabetes-2026*. Diabetes Care | Guideline / recommendation | yes | ADA Standards of Care 2026 §6 (Glycemic Goals): source of the thresholds in these rules | [PMID 41358894](https://pubmed.ncbi.nlm.nih.gov/41358894/) · [DOI](https://doi.org/10.2337/dc26-S006) |
| American Diabetes Association Professional Practice Committee (2025). *9. Pharmacologic Approaches to Glycemic Treatment: Standards of Care in Diabetes-2026*. Diabetes Care | Guideline / recommendation | yes | ADA Standards of Care 2026 §9 (Pharmacologic Approaches): source of the thresholds in these rules | [PMID 41358900](https://pubmed.ncbi.nlm.nih.gov/41358900/) · [DOI](https://doi.org/10.2337/dc26-S009) |
| American Diabetes Association Professional Practice Committee (2025). *10. Cardiovascular Disease and Risk Management: Standards of Care in Diabetes-2026*. Diabetes Care | Guideline / recommendation | yes | ADA Standards of Care 2026 §10 (Cardiovascular Disease and Risk Management): source of the thresholds in these rules | [PMID 41358899](https://pubmed.ncbi.nlm.nih.gov/41358899/) · [DOI](https://doi.org/10.2337/dc26-S010) |
| American Diabetes Association Professional Practice Committee (2025). *11. Chronic Kidney Disease and Risk Management: Standards of Care in Diabetes-2026*. Diabetes Care | Guideline / recommendation | yes | ADA Standards of Care 2026 §11 (Chronic Kidney Disease): source of the thresholds in these rules | [PMID 41358881](https://pubmed.ncbi.nlm.nih.gov/41358881/) · [DOI](https://doi.org/10.2337/dc26-S011) |
| American Diabetes Association Professional Practice Committee (2025). *13. Older Adults: Standards of Care in Diabetes-2026*. Diabetes Care | Guideline / recommendation | yes | ADA Standards of Care 2026 §13 (Older Adults): source of the thresholds in these rules | [PMID 41358888](https://pubmed.ncbi.nlm.nih.gov/41358888/) · [DOI](https://doi.org/10.2337/dc26-S013) |

## Safety: very high glucose / A1c (GLY_SAFETY)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| Umpierrez (2024). *Hyperglycemic Crises in Adults With Diabetes: A Consensus Report*. Diabetes Care | Consensus report | yes | ADA/EASD consensus on hyperglycemic crises (DKA/HHS) | [PMID 39052901](https://pubmed.ncbi.nlm.nih.gov/39052901/) · [DOI](https://doi.org/10.2337/dci24-0032) |

## Confirming diabetes-range results (DM_RANGE_*, DM_DISCORDANT)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| International Expert Committee (2009). *International Expert Committee report on the role of the A1C assay in the diagnosis of diabetes*. Diabetes Care | Expert committee report | yes | Basis for A1c >=6.5% diagnostic cut-off and confirmation | [PMID 19502545](https://pubmed.ncbi.nlm.nih.gov/19502545/) · [DOI](https://doi.org/10.2337/dc09-9033) |
| Selvin (2007). *Short-term variability in measures of glycemia and implications for the classification of diabetes*. Arch Intern Med | Cohort (repeat testing) | yes | FPG varies more than A1c on repeat testing; supports confirmation | [PMID 17646610](https://pubmed.ncbi.nlm.nih.gov/17646610/) · [DOI](https://doi.org/10.1001/archinte.167.14.1545) |

## Prediabetes: lifestyle program (PRE_A1C, PRE_FPG)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| Tuomilehto (2001). *Prevention of type 2 diabetes mellitus by changes in lifestyle among subjects with impaired glucose tolerance*. N Engl J Med | RCT | yes | Finnish DPS RCT: lifestyle cut incidence 58% in IGT | [PMID 11333990](https://pubmed.ncbi.nlm.nih.gov/11333990/) · [DOI](https://doi.org/10.1056/NEJM200105033441801) |
| Knowler (2002). *Reduction in the incidence of type 2 diabetes with lifestyle intervention or metformin*. N Engl J Med | RCT | yes | DPP RCT: lifestyle cut incidence 58%, metformin 31% vs placebo | [PMID 11832527](https://pubmed.ncbi.nlm.nih.gov/11832527/) · [DOI](https://doi.org/10.1056/NEJMoa012512) |
| Gong (2019). *Morbidity and mortality after lifestyle intervention for people with impaired glucose tolerance: 30-year results of the Da Qing Diabetes Prevention Outcome Study*. Lancet Diabetes Endocrinol | RCT (30-year follow-up) | yes | Da Qing 30-year follow-up: lifestyle delayed diabetes and lowered CVD and mortality | [PMID 31036503](https://pubmed.ncbi.nlm.nih.gov/31036503/) · [DOI](https://doi.org/10.1016/S2213-8587(19)30093-2) |

## Prediabetes: metformin for prevention

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| Diabetes Prevention Program Research Group (2009). *10-year follow-up of diabetes incidence and weight loss in the Diabetes Prevention Program Outcomes Study*. Lancet | RCT follow-up (DPPOS) | yes | DPPOS 10-year: metformin effect persists | [PMID 19878986](https://pubmed.ncbi.nlm.nih.gov/19878986/) · [DOI](https://doi.org/10.1016/S0140-6736(09)61457-4) |
| Aroda (2017). *Metformin for diabetes prevention: insights gained from the Diabetes Prevention Program/Diabetes Prevention Program Outcomes Study*. Diabetologia | RCT secondary analysis | yes | DPP/DPPOS analysis: metformin most effective with BMI>=35, higher FPG, prior GDM | [PMID 28770322](https://pubmed.ncbi.nlm.nih.gov/28770322/) · [DOI](https://doi.org/10.1007/s00125-017-4361-9) |

## Screening eligibility, rescreening, ordering a first test (NORMAL_RESCREEN, SCREEN_ORDER)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| WHO Expert Consultation (2004). *Appropriate body-mass index for Asian populations and its implications for policy and intervention strategies*. Lancet | Expert consultation | yes | Lower BMI action points for Asian populations | [PMID 14726171](https://pubmed.ncbi.nlm.nih.gov/14726171/) · [DOI](https://doi.org/10.1016/S0140-6736(03)15268-3) |
| Araneta (2015). *Optimum BMI cut points to screen asian americans for type 2 diabetes*. Diabetes Care | Cross-sectional cohort | yes | BMI >=23 cut-off for screening Asian Americans | [PMID 25665815](https://pubmed.ncbi.nlm.nih.gov/25665815/) · [DOI](https://doi.org/10.2337/dc14-2071) |
| US Preventive Services Task Force (2021). *Screening for Prediabetes and Type 2 Diabetes: US Preventive Services Task Force Recommendation Statement*. JAMA | Guideline / recommendation | yes | USPSTF 2021: screen 35-70 with overweight/obesity; rescreen every 3 years | [PMID 34427594](https://pubmed.ncbi.nlm.nih.gov/34427594/) · [DOI](https://doi.org/10.1001/jama.2021.12531) |
| Jonas (2021). *Screening for Prediabetes and Type 2 Diabetes: Updated Evidence Report and Systematic Review for the US Preventive Services Task Force*. JAMA | Meta-analysis | yes | USPSTF evidence review behind the screening interval | [PMID 34427595](https://pubmed.ncbi.nlm.nih.gov/34427595/) · [DOI](https://doi.org/10.1001/jama.2021.10403) |

## A1c goals in known diabetes (DM_A1C_ABOVE_GOAL, DM_A1C_AT_GOAL)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| UK Prospective Diabetes Study (UKPDS) Group (1998). *Intensive blood-glucose control with sulphonylureas or insulin compared with conventional treatment and risk of complications in patients with type 2 diabetes (UKPDS 33). UK Prospective Diabetes Study (UKPDS) Group*. Lancet | RCT | yes | UKPDS 33: intensive control (median A1c 7.0% vs 7.9%) cut microvascular endpoints 25% | [PMID 9742976](https://pubmed.ncbi.nlm.nih.gov/9742976/) |
| Holman (2008). *10-year follow-up of intensive glucose control in type 2 diabetes*. N Engl J Med | RCT follow-up (UKPDS) | yes | UKPDS legacy effect: MI and mortality benefit emerged over 10 years | [PMID 18784090](https://pubmed.ncbi.nlm.nih.gov/18784090/) · [DOI](https://doi.org/10.1056/NEJMoa0806470) |
| Action to Control Cardiovascular Risk in Diabetes Study Group (2008). *Effects of intensive glucose lowering in type 2 diabetes*. N Engl J Med | RCT | yes | ACCORD: targeting A1c <6% raised mortality; why goals below 6-6.5% are not general | [PMID 18539917](https://pubmed.ncbi.nlm.nih.gov/18539917/) · [DOI](https://doi.org/10.1056/NEJMoa0802743) |
| ADVANCE Collaborative Group (2008). *Intensive blood glucose control and vascular outcomes in patients with type 2 diabetes*. N Engl J Med | RCT | yes | ADVANCE: A1c 6.5% target reduced nephropathy | [PMID 18539916](https://pubmed.ncbi.nlm.nih.gov/18539916/) · [DOI](https://doi.org/10.1056/NEJMoa0802987) |

## Older adults: individualized A1c goals

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| Kirkman (2012). *Diabetes in older adults: a consensus report*. J Am Geriatr Soc | Consensus report | yes | ADA/AGS consensus: individualized A1c goals in older adults | [PMID 23106132](https://pubmed.ncbi.nlm.nih.gov/23106132/) · [DOI](https://doi.org/10.1111/jgs.12035) |
| Lipska (2015). *Potential overtreatment of diabetes mellitus in older adults with tight glycemic control*. JAMA Intern Med | Cross-sectional (NHANES) | yes | NHANES: ~60% of older adults with complex health had A1c <7% (overtreatment) | [PMID 25581565](https://pubmed.ncbi.nlm.nih.gov/25581565/) · [DOI](https://doi.org/10.1001/jamainternmed.2014.7345) |

## When A1c may mislead (A1C_RELIABILITY)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| English (2015). *The effect of anaemia and abnormalities of erythrocyte indices on HbA1c analysis: a systematic review*. Diabetologia | Systematic review | yes | Systematic review: iron-deficiency anemia raises HbA1c independent of glucose | [PMID 25994072](https://pubmed.ncbi.nlm.nih.gov/25994072/) · [DOI](https://doi.org/10.1007/s00125-015-3599-3) |
| Radin (2014). *Pitfalls in hemoglobin A1c measurement: when results may be misleading*. J Gen Intern Med | Narrative review | yes | Review of conditions that make A1c misleading (anemia, hemoglobin variants, CKD) | [PMID 24002631](https://pubmed.ncbi.nlm.nih.gov/24002631/) · [DOI](https://doi.org/10.1007/s11606-013-2595-x) |

## Kidney: UACR, eGFR, annual testing (DM_UACR, DM_EGFR, DM_EGFR_SEVERE, DM_KIDNEY_ANNUAL)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| Chronic Kidney Disease Prognosis Consortium (2010). *Association of estimated glomerular filtration rate and albuminuria with all-cause and cardiovascular mortality in general population cohorts: a collaborative meta-analysis*. Lancet | Meta-analysis | yes | CKD-PC: albuminuria >=30 mg/g and eGFR <60 independently raise mortality | [PMID 20483451](https://pubmed.ncbi.nlm.nih.gov/20483451/) · [DOI](https://doi.org/10.1016/S0140-6736(10)60674-5) |
| Fox (2012). *Associations of kidney disease measures with mortality and end-stage renal disease in individuals with and without diabetes: a meta-analysis*. Lancet | Meta-analysis | yes | CKD-PC meta-analysis: eGFR and albuminuria predict mortality/ESRD with and without diabetes | [PMID 23013602](https://pubmed.ncbi.nlm.nih.gov/23013602/) · [DOI](https://doi.org/10.1016/S0140-6736(12)61350-6) |
| Perkovic (2019). *Canagliflozin and Renal Outcomes in Type 2 Diabetes and Nephropathy*. N Engl J Med | RCT | yes | CREDENCE RCT: kidney-protective therapy in diabetic albuminuric CKD | [PMID 30990260](https://pubmed.ncbi.nlm.nih.gov/30990260/) · [DOI](https://doi.org/10.1056/NEJMoa1811744) |

## Lipids: statins (DM_STATIN_START, DM_STATIN_ASCVD, DM_STATIN_INTENSIFY, DM_LIPID_ANNUAL)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| Colhoun (2004). *Primary prevention of cardiovascular disease with atorvastatin in type 2 diabetes in the Collaborative Atorvastatin Diabetes Study (CARDS): multicentre randomised placebo-controlled trial*. Lancet | RCT | yes | CARDS RCT: statin in diabetes without high LDL cut events 37% | [PMID 15325833](https://pubmed.ncbi.nlm.nih.gov/15325833/) · [DOI](https://doi.org/10.1016/S0140-6736(04)16895-5) |
| Cholesterol Treatment Trialists' (CTT) Collaborators (2008). *Efficacy of cholesterol-lowering therapy in 18,686 people with diabetes in 14 randomised trials of statins: a meta-analysis*. Lancet | Meta-analysis | yes | CTT meta-analysis: 21% fewer major vascular events per mmol/L LDL in diabetes | [PMID 18191683](https://pubmed.ncbi.nlm.nih.gov/18191683/) · [DOI](https://doi.org/10.1016/S0140-6736(08)60104-X) |
| Grundy SM (2019). *2018 AHA/ACC/AACVPR/AAPA/ABC/ACPM/ADA/AGS/APhA/ASPC/NLA/PCNA Guideline on the Management of Blood Cholesterol*. Circulation | Guideline / recommendation | yes | LDL-C >= 190 mg/dL: high-intensity statin without risk calculation; diabetes 40-75: statin regardless of LDL | [PMID 30586774](https://pubmed.ncbi.nlm.nih.gov/30586774/) · [DOI](https://doi.org/10.1161/CIR.0000000000000625) |

## Blood pressure (DM_BP)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| ACCORD Study Group (2010). *Effects of intensive blood-pressure control in type 2 diabetes mellitus*. N Engl J Med | RCT | yes | ACCORD BP: SBP <120 vs <140; fewer strokes, no primary-outcome benefit | [PMID 20228401](https://pubmed.ncbi.nlm.nih.gov/20228401/) · [DOI](https://doi.org/10.1056/NEJMoa1001286) |
| Emdin (2015). *Blood pressure lowering in type 2 diabetes: a systematic review and meta-analysis*. JAMA | Meta-analysis | yes | Meta-analysis: BP lowering reduces mortality and CVD in type 2 diabetes | [PMID 25668264](https://pubmed.ncbi.nlm.nih.gov/25668264/) · [DOI](https://doi.org/10.1001/jama.2014.18574) |
| Brunström (2016). *Effect of antihypertensive treatment at different blood pressure levels in patients with diabetes mellitus: systematic review and meta-analyses*. BMJ | Meta-analysis | yes | Meta-analysis: benefit depends on baseline BP | [PMID 26920333](https://pubmed.ncbi.nlm.nih.gov/26920333/) · [DOI](https://doi.org/10.1136/bmj.i717) |

## Severe triglycerides (TG_SEVERE)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| Murphy (2013). *Hypertriglyceridemia and acute pancreatitis*. JAMA Intern Med | Cohort | yes | Cohort: pancreatitis risk rises with TG level | [PMID 23183821](https://pubmed.ncbi.nlm.nih.gov/23183821/) · [DOI](https://doi.org/10.1001/2013.jamainternmed.477) |
| Pedersen (2016). *Nonfasting Mild-to-Moderate Hypertriglyceridemia and Risk of Acute Pancreatitis*. JAMA Intern Med | Prospective cohort | yes | Copenhagen cohort: graded pancreatitis risk with TG | [PMID 27820614](https://pubmed.ncbi.nlm.nih.gov/27820614/) · [DOI](https://doi.org/10.1001/jamainternmed.2016.6875) |

## Very high LDL (LDL_SEVERE)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| Cholesterol Treatment Trialists’ (CTT) Collaboration (2010). *Efficacy and safety of more intensive lowering of LDL cholesterol: a meta-analysis of data from 170,000 participants in 26 randomised trials*. Lancet | Meta-analysis | yes | CTT: more intensive LDL lowering gives further event reduction | [PMID 21067804](https://pubmed.ncbi.nlm.nih.gov/21067804/) · [DOI](https://doi.org/10.1016/S0140-6736(10)61350-5) |
| Khera AV (2016). *Diagnostic Yield and Clinical Utility of Sequencing Familial Hypercholesterolemia Genes in Patients With Severe Hypercholesterolemia*. J Am Coll Cardiol | Cohort (genetic sequencing) | yes | ~2% of people with LDL >= 190 carry an FH mutation, and carriers have markedly higher coronary risk at the same LDL | [PMID 27050191](https://pubmed.ncbi.nlm.nih.gov/27050191/) · [DOI](https://doi.org/10.1016/j.jacc.2016.03.520) |

## Liver fibrosis screening with FIB-4 (LIVER_FIB4_INDET, LIVER_FIB4_HIGH)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| Sterling (2006). *Development of a simple noninvasive index to predict significant fibrosis in patients with HIV/HCV coinfection*. Hepatology | Cohort (index derivation) | yes | Original FIB-4 index (age, AST, ALT, platelets) | [PMID 16729309](https://pubmed.ncbi.nlm.nih.gov/16729309/) · [DOI](https://doi.org/10.1002/hep.21178) |
| Shah (2009). *Comparison of noninvasive markers of fibrosis in patients with nonalcoholic fatty liver disease*. Clin Gastroenterol Hepatol | Cohort (validation) | yes | FIB-4 <1.3 rules out and >2.67 rules in advanced fibrosis in fatty liver disease | [PMID 19523535](https://pubmed.ncbi.nlm.nih.gov/19523535/) · [DOI](https://doi.org/10.1016/j.cgh.2009.05.033) |
| Rinella (2023). *AASLD Practice Guidance on the clinical assessment and management of nonalcoholic fatty liver disease*. Hepatology | Guideline / practice guidance | yes | AASLD 2023: FIB-4 first, then elastography/ELF; high-risk groups include type 2 diabetes | [PMID 36727674](https://pubmed.ncbi.nlm.nih.gov/36727674/) · [DOI](https://doi.org/10.1097/HEP.0000000000000323) |
| Younossi (2019). *The global epidemiology of NAFLD and NASH in patients with type 2 diabetes: A systematic review and meta-analysis*. J Hepatol | Meta-analysis | yes | Meta-analysis: fatty liver disease in ~56% and advanced fibrosis in ~17% of people with type 2 diabetes | [PMID 31279902](https://pubmed.ncbi.nlm.nih.gov/31279902/) · [DOI](https://doi.org/10.1016/j.jhep.2019.06.021) |

## Metabolic syndrome (METSYN)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| Alberti (2009). *Harmonizing the metabolic syndrome: a joint interim statement of the International Diabetes Federation Task Force on Epidemiology and Prevention; National Heart, Lung, and Blood Institute; American Heart Association; World Heart Federation; International Atherosclerosis Society; and International Association for the Study of Obesity*. Circulation | Joint statement (criteria) | yes | Harmonized metabolic syndrome criteria used by METSYN | [PMID 19805654](https://pubmed.ncbi.nlm.nih.gov/19805654/) · [DOI](https://doi.org/10.1161/CIRCULATIONAHA.109.192644) |
| Mottillo (2010). *The metabolic syndrome and cardiovascular risk a systematic review and meta-analysis*. J Am Coll Cardiol | Meta-analysis | yes | Meta-analysis: metabolic syndrome doubles CV risk | [PMID 20863953](https://pubmed.ncbi.nlm.nih.gov/20863953/) · [DOI](https://doi.org/10.1016/j.jacc.2010.05.034) |

## Why a deterministic engine + grader (design rationale)

| Paper | Type | Humans | Key finding | Links |
|---|---|---|---|---|
| Kawamoto (2005). *Improving clinical practice using clinical decision support systems: a systematic review of trials to identify features critical to success*. BMJ | Systematic review of RCTs | yes (review of human trials) | CDS features critical to success (design rationale) | [PMID 15767266](https://pubmed.ncbi.nlm.nih.gov/15767266/) · [DOI](https://doi.org/10.1136/bmj.38398.500764.8F) |
| Khunti (2013). *Clinical inertia in people with type 2 diabetes: a retrospective cohort study of more than 80,000 people*. Diabetes Care | Retrospective cohort | yes | 81,573 UK patients: years of delay before treatment intensification | [PMID 23877982](https://pubmed.ncbi.nlm.nih.gov/23877982/) · [DOI](https://doi.org/10.2337/dc13-0331) |
| Kwan (2020). *Computerised clinical decision support systems and absolute improvements in care: meta-analysis of controlled clinical trials*. BMJ | Meta-analysis | yes | Meta-analysis of 122 CDS trials (design rationale) | [PMID 32943437](https://pubmed.ncbi.nlm.nih.gov/32943437/) · [DOI](https://doi.org/10.1136/bmj.m3216) |
| US FDA (2022). *Clinical Decision Support Software: Guidance for Industry and FDA Staff*. FDA guidance (revised Jan 2026) | Regulatory guidance | n/a | Non-device CDS must let clinicians independently review the basis for each recommendation | [DOI](https://www.fda.gov/media/109618/download) |
| Hager (2024). *Evaluation and mitigation of the limitations of large language models in clinical decision-making*. Nat Med | Evaluation study (LLMs on MIMIC-IV cases) | yes | LLMs did not follow guidelines on 2,400 real cases (design rationale) | [PMID 38965432](https://pubmed.ncbi.nlm.nih.gov/38965432/) · [DOI](https://doi.org/10.1038/s41591-024-03097-1) |

## Not in PubMed (preprints): design rationale

| Source | Finding | Link |
|---|---|---|
| Atil et al. 2024, *Non-Determinism of "Deterministic" LLM Settings* | 5 LLMs, 8 tasks, temperature 0 + fixed seed: outputs still varied across runs | [arXiv:2408.04667](https://arxiv.org/abs/2408.04667) |
| Ouyang et al. 2023, *LLM is Like a Box of Chocolates* | Temperature 0 reduces but does not remove non-determinism | [arXiv:2308.02828](https://arxiv.org/abs/2308.02828) |
| Zheng et al. 2023, *Judging LLM-as-a-Judge* (NeurIPS) | LLM judges show position, verbosity and self-preference bias; GPT-4 still agreed with humans >80% | [arXiv:2306.05685](https://arxiv.org/abs/2306.05685) |

These are studies of AI systems, not human subjects.
