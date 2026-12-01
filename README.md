# Bloodwork → Action: Guideline-Sourced Diabetes Follow-Up Plans

**SF × MIT Hack Day: Peptides, Claims vs Evidence** · Sundai Boston · MIT IHQ · Nov 29, 2026
**Track 2, Blood tests:** *Results to action* + *Graders*

> ⚠️ **Decision support, not medical advice.** This tool flags lab values that cross published guideline thresholds and suggests follow-up to discuss with a clinician. It does not diagnose. A single lab result is never a diagnosis.

---

## 0. Current system (what is built and running)

**Run it** (from the repo root):

```bash
cp .env.example .env     # optional: add ONE key (Anthropic, Gemini or Groq); only the doctor panel needs it
make setup               # first time: backend (uv) + frontend (npm) dependencies
make dev                 # backend http://localhost:8000 (API docs /docs) + frontend http://localhost:5173
```

On first start the backend loads everything automatically (about 5 s): **8,880 real NHANES adults + 384 synthetic visits + 3 demo cases** and the evidence library (**24 published papers from PubMed Central**). Without an API key the doctor panel runs in mock mode, with labelled fake plans. The rule analysis never needs a key.

| Piece | What it does | Where |
|---|---|---|
| **Rule engine** | 30 guideline rules (ADA 2026, USPSTF, KDIGO, AHA/ACC) evaluated deterministically | `rules/rule_table.csv`, `backend/app/guideline/` |
| **Analysis** | `POST /api/cases/{id}/analyze`, the "Analyze with evidence" button. Runs the rules and returns ranked, dated actions, each with a verbatim quote from a paper linked to that rule. `ANALYSIS_MODE=llm` switches to Claude instead | `backend/app/rag/rules_plan.py` |
| **Evidence library** | 24 published journal articles from `evidence/papers.csv`, all from **PubMed Central**: 8 as the original PDF, 16 as PMC full text (PMC distributes only the text for these, mostly author manuscripts; stored as plain text with a header naming PMC). Each document shows its PMC citation and links to the original article. 20 of 30 rules have linked papers (`backend/corpus/manifest.json` `rule_ids`) | `backend/corpus/`, `make corpus` |
| **Real data** | `data/processed/nhanes_dm.parquet`: one visit per adult. Fasting glucose only for fasters, diabetes meds count as diagnosed, usual-care answers kept | `backend/app/data/datasets.py`, `make data` |
| **Synthetic data** | 96 fictional patients × 4 visits in 12 scenarios (normal → pre → diabetes, severe → controlled, kidney progression, overtreatment, …) for testing rules over time | `data/synthetic/` |
| **Doctor panel** | 5 LLM doctor styles + blinded judge + consensus, scored against the rule plan (max 25 cases per run) | `POST /api/evaluations`, `backend/prompts/doctors/` |
| **Frontend** | Cases (search + NHANES/Synthetic filter), case detail (doctor/patient view, citations → PDF page), Evidence Library, Doctor Panel | `frontend/` |

**Check the rules:**

| Command | What it checks |
|---|---|
| `cd backend && uv run pytest` | ~100 tests (96 pass, 2 skipped without an API key): API contract, rule engine boundaries, ingest, and the **synthetic regression** (`tests/test_synthetic_regression.py`): clinical invariants on all 384 visits, each of the 96 patients follows its scenario path, and a golden snapshot of every fired rule (`UPDATE_GOLDEN=1` after an intended rule change) |
| `make rules-report` | All 30 rules over every stored case: firing counts per dataset, rules that never fire, and scenario paths (`backend/storage/reports/rules_report.json`) |

**Known limitations:**
- NHANES has no blood pressure, BMI or CVD history, so `DM_BP`, `DM_STATIN_ASCVD` and the BMI-based screening criteria only fire on synthetic data.
- NHANES exam dates aren't public, so due dates for NHANES cases count from today.
- Each NHANES adult has a single time point; only the synthetic patients have trajectories.
- 10 rules have no linked paper whose full text is in PMC (`GLY_SAFETY`, `NORMAL_RESCREEN`, `SCREEN_ORDER`, `DM_A1C_ABOVE_GOAL`, `DM_A1C_MISSING`, `DM_A1C_AT_GOAL`, `DM_LIPID_ANNUAL`, `TG_SEVERE`, `A1C_RELIABILITY`, `METSYN`); their sources (ADA Standards 2026, UKPDS, USPSTF 2021, …) are paywalled. These rules quote the closest passage from the library instead.
- The hand-labelled gold set for scoring accuracy against clinicians is still empty.

Original build plan (kept for reference): [`backend/PLAN.md`](backend/PLAN.md), [`frontend/PLAN.md`](frontend/PLAN.md), interface [`contracts/`](contracts/README.md). The sections below are the design plan from the start of the day.

## 1. Problem

Track 2 asks for:

- **Results to action:** "agents that take one panel of blood tests and return what to do, ranked and dated, each item sourced to a guideline."
- **Graders:** "when clinicians are asked to create a follow-up plan based on a blood test, their advice often differs. Can you create an agent that is able to solve this problem?"

Our answer, focused on **type 2 diabetes and prediabetes**:

1. A **guideline rule engine**, built mainly on the **ADA Standards of Care**, that turns a glycemic + cardiometabolic panel into a **ranked, dated list of follow-up actions** with a citation on every item.
2. A **grader agent** that takes a clinician's free-text follow-up plan, extracts its actions, and scores them against the rule engine's cited plan: what matches, what's missing, what has no guideline basis, and which retest intervals are off.
3. A **decision tree trained on NHANES** as a data-driven baseline for "who should get tested," compared against the ADA and USPSTF screening criteria.
4. **Evidence that advice really does vary.** NHANES records what participants were *actually told* (prediabetes diagnosis, A1c goal). We compare that against what the guideline says should have happened.

## 2. Why diabetes (feasibility check)

| Question | Answer |
|---|---|
| Are the guideline thresholds crisp and lab-based? | ✅ Yes. ADA defines diabetes and prediabetes directly from HbA1c and fasting glucose, says when to confirm with a repeat test, and sets retest intervals (yearly for prediabetes, at least every 3 years for normal results, every 3–6 months for A1c in known diabetes) |
| Is the core data in NHANES? | ✅ HbA1c (`LBXGH`, ~9.7k people), fasting glucose (`LBXGLU`, ~4.7k in the fasting subsample), lipids, BP, BMI, waist, kidney markers, demographics |
| Is there something to compare the rules against? | ✅ `P_DIQ` has *doctor told you have diabetes* (`DIQ010`), *ever told prediabetes* (`DIQ160`), *blood test in past 3 years* (`DIQ180`), medications, *last A1c*, and *what the doctor says your A1c should be* (`DIQ291`) |
| Does it fit "Graders"? | ✅ ADA and USPSTF disagree on who to screen (age 35 cut-off, BMI 23 vs 25). NHANES lets us measure how many people with lab-defined prediabetes were **never told**, and how often no A1c goal was given at all. The grader agent turns this into a working tool |
| Risks | Single time-point labs (no repeat test), a small fasting subsample, circularity if the tree sees HbA1c/FPG (avoided in §9), and self-report bias in the "what you were told" questions |

**Verdict: feasible, and a stronger story than general CV risk.** The thresholds are cleaner, there's a built-in "what were people actually told" comparison, and the guidelines disagree with each other in places we can demo.

## 3. Design principles

1. **Flag + follow-up, not diagnosis.**
   ✅ "Your HbA1c (6.8%) is above the ADA threshold of 6.5%. A single result needs confirmation: repeat the test within ~2–4 weeks and discuss with your doctor. *[ADA Standards of Care, §2]*"
   ❌ "You have diabetes."
2. **Guideline rules are the backbone; ML and LLMs support it.** Every user-facing action comes from a cited rule. The tree is a benchmark. The LLM extracts and explains, but never invents an action.
3. **Every output is traceable:** finding → rule ID → guideline section (+ evidence grade) → PubMed papers.
4. **Deterministic core.** The same panel always gives the same plan. The grader compares any clinician plan to that reference, so disagreement becomes measurable instead of anecdotal.
5. **Missing data is an action.** If a test the guideline expects is absent (for example UACR in known diabetes), the plan says "order this test" instead of silently skipping it.

## 4. Process flow

```mermaid
flowchart TD
    A["Blood panel + context<br/>labs, vitals, demographics"] --> B["Normalizer<br/>units, eGFR, BP mean"]
    B --> T["Decision tree baseline<br/>non-glycemic risk"]
    B --> D{"Known diabetes?"}
    D -- No --> PA["Pathway A: screening<br/>confirm, prediabetes, rescreen"]
    D -- Yes --> PB["Pathway B: monitoring<br/>A1c goal, kidney, BP, LDL"]
    PA --> R["Rule engine + safety check<br/>ADA, USPSTF, KDIGO"]
    PB --> R
    R --> E["Evidence linker<br/>guideline section + PubMed"]
    E --> P["Planner<br/>rank, date, merge retests"]
    T --> P
    P --> DV["Doctor view<br/>rules, citations, tree"]
    P --> PV["Patient view<br/>plain language, calendar"]
    P --> G["Grader agent<br/>scores clinician plans"]
    C["Clinician plan<br/>free text"] --> G

    classDef rules fill:#E1F5EE,stroke:#0F6E56,color:#085041
    classDef agent fill:#EEEDFE,stroke:#534AB7,color:#3C3489
    class PA,PB,R,E,P rules
    class T,G agent
```

Teal = guideline rules path. Purple = ML and agents. The safety check runs on every patient regardless of pathway.

**Doctor view:** every value against its threshold, which rule fired, the guideline section + evidence grade, supporting papers, tree vs rule agreement, and **an ADA vs USPSTF comparison** where the two differ.

**Patient view:** a plain-language summary, "questions to ask your doctor," a retest calendar, and a "not a diagnosis" banner.

**Grader view:** a clinician plan side by side with the reference plan, each item marked matched / missing / extra / wrong interval, with the citation for each.

## 5. Scope

### 5.1 Patient pathways

| Pathway | Who | Example actions |
|---|---|---|
| **A. Screening / detection** | No known diabetes | Confirm a diabetes-range result with a repeat test · prediabetes → lifestyle program, retest yearly · normal → rescreen in 3 years if eligible |
| **B. Known diabetes, monitoring** | `has_diabetes = true` | A1c above goal → discuss treatment, retest in 3 months · at goal → retest in 6 months · annual kidney (UACR + eGFR), lipid, and BP checks · missing tests → order them |
| **Safety** | Anyone | Very high glucose / A1c → prompt clinical contact |

### 5.2 Inputs

| Input | Unit | NHANES var (file) | Role |
|---|---|---|---|
| HbA1c | % | `LBXGH` (P_GHB) | **Core** |
| Fasting glucose | mg/dL | `LBXGLU` (P_GLU, fasting) | **Core** |
| LDL-C | mg/dL | `LBDLDL` (P_TRIGLY, fasting) | Diabetes CV risk (ADA §10) |
| Triglycerides | mg/dL | `LBXTR` (P_TRIGLY, fasting) | Metabolic risk |
| HDL-C | mg/dL | `LBDHDD` (P_HDL) | Metabolic risk |
| Total cholesterol | mg/dL | `LBXTC` (P_TCHOL) | Context |
| Urine albumin/creatinine ratio | mg/g | `URDACT` (P_ALB_CR) | Kidney (ADA §11) |
| Serum creatinine → eGFR | mg/dL | `LBXSCR` (P_BIOPRO) | Kidney; eGFR via CKD-EPI 2021 (race-free) |
| Fasting insulin | µU/mL | `LBXIN` (P_INS) | Optional: HOMA-IR context only, no guideline threshold |
| Systolic / diastolic BP | mmHg | `BPXOSY1-3` / `BPXODI1-3` (P_BPXO) | Mean of the readings; ADA target <130/80 |
| BMI, waist | kg/m², cm | `BMXBMI`, `BMXWAIST` (P_BMX) | Screening eligibility; metformin consideration |
| Age, sex, race/ethnicity | | `RIDAGEYR`, `RIAGENDR`, `RIDRETH3` (P_DEMO) | Screening criteria. Race is used **only** for the Asian-American BMI cut-off (≥23) |
| Smoking | | `SMQ040` (P_SMQ) | Risk factor |
| Known diabetes / meds | | `DIQ010`, `DIQ050`, `DIQ070` (P_DIQ) | Pathway switch |
| Statin use | | `BPQ100D` (P_BPQ) | Needed for `DM_LDL` (start vs intensify) |
| Hypertension history | | `BPQ020`, `BPQ040A` (P_BPQ) | ADA screening risk factor |
| Family history of diabetes | | `MCQ300C` (P_MCQ) | ADA screening risk factor |
| CVD history | | `MCQ160C/D/E/F` (P_MCQ) | ADA screening risk factor; statin intensity |
| Survey design | | `WTMECPRP`, `WTSAFPRP`, `SDMVPSU`, `SDMVSTRA` | Weighted estimates with correct CIs |

**Dropped:** ApoB and Lp(a) (not in this dataset). hs-CRP is context only (no ADA threshold). Physical inactivity and PCOS are ADA screening risk factors we don't model; say so in E1.

**Dataset:** NHANES **2017–March 2020 pre-pandemic** (`P_` files). 14,300 people were examined, and the fasting subsample has **5,090 records** (4,476 with a valid fasting weight `WTSAFPRP`). The base table comes from the starter repo (§5.3); [`ml/build_nhanes_diabetes.py`](ml/build_nhanes_diabetes.py) adds the tables it's missing (see §15).

### 5.3 Dataset: `lab-action-datasets` (starter repo)

**Source:** https://github.com/sergeicu/lab-action-datasets · full guide in [`data/README.md`](data/README.md)

The script `scripts/build_nhanes_2017_2020.py` produces **one row per adult**: **9,693 adults × 83 columns**. Each row has about 45 labs, the "did a doctor tell you to…" advice flags, diagnosis and treatment answers, and named prescriptions. No synthetic data is needed for the labs.

```bash
git clone https://github.com/sergeicu/lab-action-datasets.git ../lab-action-datasets
cd ../lab-action-datasets && pip install -r requirements.txt
python scripts/build_nhanes_2017_2020.py --out ../SundAI-Bloodwork-Evaluation/data/raw/nhanes_2017_2020_adults.csv
```

| Our input | Column | Adults with a value |
|---|---|---|
| HbA1c | `hba1c_pct` | 8,464 |
| Fasting glucose | `glucose_fasting_mg_dl` | 4,173 (**3,956 with `wt_fasting > 0`**; use only these) |
| LDL / TG | `ldl_friedewald_mg_dl` / `triglycerides_mg_dl` | ~4,100 |
| HDL / total chol | `hdl_mg_dl` / `total_chol_mg_dl` | 8,298 |
| UACR | `urine_alb_creat_mg_g` | 8,729 |
| Creatinine (→ eGFR) | `creatinine_mg_dl` | 8,257 |
| Insulin / hs-CRP | `insulin_uu_ml` / `hscrp_mg_l` | 4,079 / 8,237 |
| Diagnosis / meds | `told_diabetes`, `told_prediabetes`, `taking_insulin`, `taking_diabetes_pills`, `rx_metformin` | ✓ |

**Missing; `ml/build_nhanes_diabetes.py` adds these from the same source:** BMI + waist (`P_BMX`), BP (`P_BPXO`), smoking (`P_SMQ`), family + CVD history (`MCQ300C`, `MCQ160C/D/E/F` in `P_MCQ`), the extra `P_DIQ` questions (`DIQ291` A1c goal, `DIQ275`, `DIQ180`, `DIQ360`, `DID341`), and pregnancy + survey design (`RIDEXPRG`, `SDMVPSU`, `SDMVSTRA` in `P_DEMO`). Statin use (`taking_chol_meds` = `BPQ100D`) and hypertension history (`told_high_bp`) are already in the starter table.

**Key counts (unweighted):**
- 1,423 have diagnosed diabetes; of these, 647 have A1c ≥ 7 and 457 have UACR ≥ 30.
- **2,185 have prediabetes-range A1c without a diabetes diagnosis, and only 412 (19%) were ever told they had prediabetes.**
- 285 have diabetes-range A1c but no diagnosis.

**It's also an Autolab "hill"** (`lab-to-action`): a train/held-out split predicting 8 "usual care" labels, including `told_prediabetes` and `rx_metformin`, scored by macro AUROC (best reported score 0.79). These labels record **what doctors did, not what the guideline says**. We use them as a comparison, not as ground truth.

### 5.4 Out of scope (say so in the demo)

- Type 1 diabetes, gestational diabetes, pregnancy (`RIDEXPRG`), and anyone under 18.
- Medication selection and dosing. We say "discuss treatment options," never "start drug X at Y mg."
- OGTT, which isn't in this NHANES cycle.

## 6. Rule set

> **Source of truth: [`rules/rule_table.csv`](rules/rule_table.csv) (30 rules)**, with judgment calls in [`rules/notes.md`](rules/notes.md). The table below is the original draft from the plan.

| Rule ID | Pathway | Trigger | Action | Priority | Retest | Source |
|---|---|---|---|---|---|---|
| `GLY_SAFETY` | any | A1c > 10% **or** glucose ≥ 300 (fasting or random) | Prompt clinical contact | urgent | 0–7 d | Threshold adapted from ADA §9 (used there for starting insulin) |
| `DM_RANGE_BOTH` | A | A1c ≥ 6.5 **and** FPG ≥ 126 (same sample) | Two tests above threshold → schedule a visit to discuss evaluation | high | 14 d | ADA §2 |
| `DM_RANGE_A1C` / `DM_RANGE_FPG` | A | Only one test available, ≥ threshold | Repeat the test to confirm | high | 14–28 d | ADA §2 |
| `DM_DISCORDANT` | A | One test in diabetes range, the other below | Repeat the test that was above threshold | high | 14–28 d | ADA §2 |
| `PRE_A1C` / `PRE_FPG` | A | A1c 5.7–6.4 / FPG 100–125 | Lifestyle program (DPP); retest yearly | moderate | 365 d | ADA §2, §3 |
| `PRE_METFORMIN` | A | Prediabetes **and** BMI ≥ 35 **and** age 25–59 (ADA also cites higher FPG ~≥110 / A1c ~≥6.0; verify wording) | Ask about metformin for prevention | moderate | 365 d | ADA §3 |
| `NORMAL_RESCREEN` | A | Normal **and** (age ≥ 35 **or** (BMI ≥ 25 [≥ 23 Asian] **and** ≥ 1 risk factor)) | Rescreen in 3 years | routine | 1095 d | ADA §2; USPSTF 2021 |
| `SCREEN_ORDER` | A | No A1c **and** no FPG in the panel **and** screening criteria met | Order A1c or FPG (if none in 3 years) | moderate | 30 d | ADA §2; USPSTF 2021 |
| `DM_A1C_ABOVE_GOAL` | B | A1c ≥ 7 (age < 65) or A1c ≥ 8 (age ≥ 65) | Discuss treatment adjustment | high | 90 d | ADA §6, §13 |
| `DM_A1C_INDIVIDUALIZE` | B | Age ≥ 65 **and** A1c 7.0–7.9 | Ask what your individual A1c goal is | moderate | 90 d | ADA §6, §13 |
| `DM_A1C_AT_GOAL` | B | Below the goal above (not when `DM_OVERTREATMENT` fires) | Continue; retest | routine | 180 d | ADA §6 |
| `DM_OVERTREATMENT` | B | Age ≥ 65 **and** A1c < 6.5 **and** on insulin or sulfonylurea | Assess hypoglycemia; discuss deintensifying | high | 30 d | ADA §6, §13 |
| `DM_A1C_MISSING` | B | No A1c in the panel | Order A1c (if none in 3–6 months) | moderate | 30 d | ADA §6 |
| `DM_KIDNEY_ANNUAL` | B | UACR or eGFR missing | Order UACR and eGFR (if not done in 12 months) | moderate | 30 d | ADA §11 |
| `DM_UACR` | B | UACR ≥ 30 mg/g | Repeat to confirm (2 of 3 over 3–6 mo); discuss kidney protection | high | 90 d | ADA §11; KDIGO 2022 |
| `DM_EGFR` | B | eGFR 30–59 | Repeat to confirm; discuss kidney evaluation; review medication doses | high | 90 d | ADA §11 |
| `DM_EGFR_SEVERE` | B | eGFR < 30 | Refer to nephrology; review medication doses | high | 30 d | ADA §11; KDIGO 2022 |
| `DM_STATIN_START` | B | Age 40–75 **and** not on statin **and** no ASCVD | Discuss starting a statin (recommended regardless of LDL) | moderate | 84 d | ADA §10 |
| `DM_STATIN_ASCVD` | B | ASCVD history (any age) **and** not on statin | Discuss high-intensity statin | high | 30 d | ADA §10 |
| `DM_STATIN_INTENSIFY` | B | On statin **and** (LDL ≥ 70 **and** ≥ 1 CV risk factor, **or** ASCVD **and** LDL ≥ 55) | Discuss higher-intensity therapy | moderate | 84 d | ADA §10 |
| `DM_LIPID_ANNUAL` | B | LDL missing | Order a lipid panel (if not done in 12 months) | routine | 30 d | ADA §10 |
| `DM_BP` | B | Mean BP ≥ 130/80 | Discuss BP management | moderate | 30 d | ADA §10 |
| `LDL_SEVERE` | any | LDL ≥ 190 | Discuss high-intensity statin; consider familial hypercholesterolemia evaluation | high | 30 d | 2018 AHA/ACC; ADA §10 |
| `TG_SEVERE` | any | TG ≥ 500 | Evaluate secondary causes; pancreatitis risk | high | 30 d | ADA §10; 2018 AHA/ACC |
| `LIVER_FIB4_INDET` | any | Diabetes or prediabetes, age ≥ 35, FIB-4 1.3–2.67 | Discuss liver stiffness assessment (elastography / ELF) | moderate | 90 d | ADA §4; AASLD 2023 |
| `LIVER_FIB4_HIGH` | any | Diabetes or prediabetes, age ≥ 35, FIB-4 > 2.67 | Discuss hepatology referral | high | 30 d | ADA §4; AASLD 2023 |
| `A1C_RELIABILITY` | any | A1c present **and** (anemia **or** eGFR < 30) | A1c may mislead; consider glucose-based tests or fructosamine | routine | 30 d | ADA §2, §6 |
| `METSYN` *(stretch)* | A | ≥ 3 of: waist, TG ≥ 150, low HDL, BP ≥ 130/85, FPG ≥ 100 | Flag metabolic syndrome cluster; lifestyle | moderate | 365 d | Harmonized criteria 2009 |

**Notes for `rules/notes.md`:**
- The 14–28 d confirmation intervals are **team judgment** (ADA says to repeat "without delay"). Label them that way.
- The age ≥ 65 → <8% goal is a **simplification** of ADA's individualized goals (healthy older adults <7.0–7.5%, complex health <8.0%). We don't have frailty data, so the rule asks the patient to confirm their goal instead of asserting one.
- `GLY_SAFETY` is our safety net, not an ADA alert. Cite it as "adapted from."

## 7. Grader agent

**Problem:** two clinicians given the same panel write different plans. Nobody can say which one is closer to the guideline without reading both by hand.

**How it works:**

1. **Extract (LLM, Claude):** turn the free-text plan into structured actions `{action_type, test, interval_days}` using a fixed vocabulary that maps to our rule IDs. Temperature 0, output validated against `grade.schema.json`.
2. **Compare (deterministic):** match extracted actions against the rule engine's plan for the same panel.
3. **Score:**
   - **Matched:** in both plans, interval within tolerance
   - **Missed:** a rule fired, the clinician didn't address it
   - **Extra:** in the clinician plan, no guideline rule supports it (flagged, not marked wrong)
   - **Interval mismatch:** right action, retest date outside the guideline window
   - **Priority order:** does the clinician's first item match our top-priority item
4. **Return** a score plus the citation for every item, so the clinician can check each call.

**Demo:** grade two conflicting plans for Patient C. One misses the kidney confirmation, the other sets a 12-month A1c retest. The grader shows both gaps with ADA citations.

## 8. Shared contracts (agree on these in the first hour)

These are in [`schemas/`](schemas/): `panel.schema.json`, `plan.schema.json`, `grade.schema.json`, and `rule_table.schema.md`.

```
POST /analyze             Panel → Plan
POST /grade               Panel + clinician plan text → Grade
GET  /rules               all rules
GET  /rules/{rule_id}     rule + guideline + papers
GET  /patients/demo       demo panels
GET  /compare/{patient}   ADA vs USPSTF screening verdicts
GET  /health
```

**Ranking:** priority (urgent > high > moderate > routine) → evidence grade (ADA A > B > C > E) → relative exceedance.
**Dating:** `due_date = panel_date + retest_days`. Duplicate retests (e.g., A1c from two rules) merge into one action with the **earliest** date.

## 9. ML + evaluation plan

We avoid circularity: **the tree never sees HbA1c or FPG when predicting a label defined by HbA1c/FPG.**

| # | Experiment | Data | Result to show |
|---|---|---|---|
| **E1** | **"Who should get tested?"** The tree predicts lab-defined dysglycemia (A1c ≥ 5.7 or FPG ≥ 100) from **non-glycemic** features (age, BMI, waist, BP, TG, HDL, sex, race/eth, smoking, family history, CVD history). Compare against the **ADA** and **USPSTF 2021** screening criteria | All adults (A1c) / fasting subsample | Sensitivity, specificity, and **yield** (cases found per person screened) for each; κ between them. ADA screens everyone ≥ 35, so its sensitivity there is trivially high: **focus the comparison on adults under 35**, where the criteria actually diverge |
| **E2** | **The undiagnosed gap.** Of people with lab-defined prediabetes or diabetes, what share were **never told** (`DIQ010` ≠ 1, `DIQ160` ≠ 1)? | Weighted (`WTMECPRP` / `WTSAFPRP`) with `SDMVPSU` / `SDMVSTRA` for CIs | "X% of US adults with prediabetes-range labs were never told" (the headline number) |
| **E3** | **Variation in A1c goals.** Among people with diagnosed diabetes: distribution of `DIQ291`, especially **"no goal given"**, and goals that don't fit age. Note that different goals for different ages is guideline-concordant, not disagreement | P_DIQ | One chart. Care-process gaps (eye exam `DIQ360`, foot check `DID341`) are **stretch only** |
| **E4** | **Gold-set accuracy** of the rule engine | Organizer gold set if provided; else `gold_set/` | Action-set F1, exact match on retest interval, top-priority match |
| **E5** | **Grader extraction accuracy** | 10 hand-written clinician plans (Bio 2) | Action extraction precision / recall vs hand labels |

**Gold set rule:** cases in `gold_set/` must be labeled by someone who did **not** write the rule table, working directly from the ADA text. Otherwise F1 just measures whether the code matches the CSV.

**Expected limitations to report:** single time-point labs (results are "lab-defined," not diagnoses); self-report recall bias; a small fasting subsample (~4.5k); ADA risk factors we can't model (physical inactivity, PCOS); a small, team-labeled gold set.

## 10. Evidence retrieval

> **As built:** `evidence/papers.csv` → `make corpus` (`backend/app/corpus/fetch.py`) downloads full text from the PMC Open Access dataset (original PDF when PMC provides one, otherwise PMC's article text) and records the PMC citation + article URL → `backend/corpus/manifest.json` links each paper to its `rule_ids` → each fired rule quotes a passage from its own papers. Papers whose full text is not in PMC are not used.

Bio 2 pulls 2–3 papers per rule from PubMed / Europe PMC and Consensus, preferring meta-analyses and RCTs, and saves PMIDs in `evidence/`. Suggested Consensus questions:

| Rule / experiment | Question |
|---|---|
| `PRE_*` | Does intensive lifestyle intervention prevent type 2 diabetes in adults with prediabetes? |
| `PRE_METFORMIN` | Does metformin reduce progression from prediabetes to type 2 diabetes? |
| `DM_RANGE_*` | How reproducible are HbA1c and fasting glucose on repeat testing for diabetes diagnosis? |
| `NORMAL_RESCREEN`, E1 | How do USPSTF 2021 and ADA diabetes screening criteria compare in sensitivity? |
| Patient B | Should Asian Americans be screened for diabetes at a lower BMI? |
| `DM_A1C_*` | Does intensive glucose control reduce cardiovascular events in type 2 diabetes? / What HbA1c targets are safe for older adults? |
| `DM_UACR`, `DM_EGFR` | Does albuminuria predict kidney failure in type 2 diabetes? |
| `DM_STATIN_*` | Does statin therapy reduce cardiovascular events in adults with diabetes? |
| `DM_BP` | Does a blood pressure target below 130/80 improve outcomes in type 2 diabetes? |
| `TG_SEVERE` | Does severe hypertriglyceridemia increase acute pancreatitis risk? |
| E2 | What proportion of US adults with prediabetes are unaware of it? |
| Grader | How much do physicians vary in follow-up of abnormal HbA1c results? |

## 11. Team and ownership

| Person | Role | Folder | Owns |
|---|---|---|---|
| Bioinfo 1 | Clinical rules | [`rules/`](rules/) | Verify §6 against ADA / USPSTF / KDIGO; fill section numbers and evidence grades |
| Bioinfo 2 | Evidence + test cases | [`evidence/`](evidence/), [`gold_set/`](gold_set/) | Papers per rule (§10); 25 gold cases; 10 clinician plans for the grader |
| ML | Baseline + evaluation | [`ml/`](ml/) | NHANES build script, E1–E3, E5 scoring |
| CS 1 | Backend | [`backend/`](backend/) | Normalizer (eGFR, BP mean), rule engine, planner, `/grade` extraction + comparison, API |
| CS 2 | Frontend | [`frontend/`](frontend/) | Doctor, patient, and grader views; ADA-vs-USPSTF panel |
| Everyone | Demo | [`demo/`](demo/) | Patients, pitch, rehearsal |

## 12. Timeline (demos at 6:30)

| Time | Phase | Exit criteria |
|---|---|---|
| **10:30–11:30** | Lock scope | Rule list (§6) accepted; schemas frozen (incl. `grade.schema.json`); `build_nhanes_diabetes.py` running; 3 mock patients |
| **11:30–1:00** | Build I | Bio 1: all §6 rules in CSV. Bio 2: papers for 3 rules + 8 gold cases. ML: NHANES CSV built, E2 number. CS 1: `/analyze` on CSV. CS 2: UI on mock JSON |
| 1:00 | Lunch + sync | Any schema changes? |
| **1:30–2:30** | Build II | Rules verified; E1 tree trained; evidence cache; CS 1: `/grade` extraction prompt working on 3 plans; both main views render |
| **2:30–4:30** | Integrate | End to end on demo patients; grader view; ADA vs USPSTF panel; ≥ 20 gold cases; 10 clinician plans; E3 chart |
| **4:30–5:30** | Evaluate + fix | E4 and E5 scores; fix the top failures |
| **5:30–6:30** | Polish | Freeze code at 6:00; pitch; two rehearsals |

**If behind, cut in this order:** `METSYN` → E3 care-process gaps → tree risk in the UI → ADA vs USPSTF panel. Never cut the grader or citations.

## 13. Demo story (≈ 4 min)

1. **Hook (20s):** "X% of US adults with prediabetes-range labs were never told. When they are, the plan depends on which doctor and which guideline. *[E2 + E3 numbers]*"
2. **Patient A: undiagnosed, diabetes range (50s).** A1c 7.1 + FPG 142, no diagnosis → "two tests above threshold, schedule a visit" → click through to ADA §2 + papers.
3. **Patient B: the guidelines disagree (50s).** Age 30, Asian American, BMI 24, family history of diabetes, A1c 5.9. ADA would have screened her (BMI ≥ 23 + a risk factor); USPSTF wouldn't (under 35). Her labs are in the prediabetes range, so the USPSTF criteria would have missed her. Show the tree's view, then the patient view.
4. **Patient C: known diabetes, two clinicians (60s).** A1c 8.4, UACR 45, BP 138/84 → our ranked plan (A1c retest at 3 mo, kidney confirmation, BP discussion). Then grade two real-style clinician plans: one misses the kidney confirmation, one sets a 12-month A1c retest. The grader flags both, with citations.
5. **Results (30s):** gold-set F1, grader extraction accuracy, E1 (tree vs ADA vs USPSTF in under-35s), 100% citation coverage.
6. **Limitation (20s):** single time-point labs; not a diagnosis; small team-built test sets.

## 14. Open questions (resolve by 11:30)

- [x] Starter data: `lab-action-datasets` (§5.3). It has usual-care labels but no guideline gold set, so we still hand-label `gold_set/` for E4 (an organizer gold set would replace it if one appears).
- [ ] Do we submit our tree to the `lab-to-action` hill? If yes, exclude `heldout_seqn.csv` from training.
- [ ] Confirm the `DIQ291` code labels against the CDC codebook, including "no goal given" (counts are in `data/README.md` §4).
- [ ] Which ADA Standards edition to cite (the current-year *Diabetes Care* supplement): Bio 1.
- [ ] Confirm current ADA wording for `PRE_METFORMIN` and statin intensity: Bio 1.
- [ ] Stack: FastAPI + React (Vite), or Streamlit if time is short.

## 15. Quick start

See **§0**. In short: `make setup && make dev`, then open http://localhost:5173. Other commands:

| Command | Purpose |
|---|---|
| `make data` | Re-import NHANES + synthetic data (also automatic on first start, and when a data file changes) |
| `make corpus` | Rebuild the evidence index from `backend/corpus/papers/` |
| `make rules-report` | Run all rules over every stored case |
| `make test` | Backend tests (mock LLM, free) + frontend build |
| `uv run --with pandas --with pyarrow --with numpy python data/synthetic/generate_trajectories.py` | Regenerate the synthetic trajectories |

## 16. Repository layout

```
.
├── README.md            ← this file (§0 = current system)
├── Makefile             setup / dev / data / corpus / rules-report / test
├── contracts/           API contract between backend and frontend (openapi.yaml + examples)
├── rules/               rule_table.csv (30 rules), action_vocab.csv, notes.md
├── evidence/            papers.csv, rule_pmids.json, PAPERS.md (PubMed-verified evidence per rule)
├── data/
│   ├── processed/       nhanes_dm.parquet (real NHANES 2017-2020 adults)
│   └── synthetic/       multi-visit synthetic trajectories + generator
├── backend/
│   ├── app/guideline/   rule engine (safe expression evaluator, normalizer, planner, grader)
│   ├── app/rag/         rules_plan.py (rules → plan + evidence), LLM doctor plans, citation validation
│   ├── app/data/        dataset import, rules report
│   ├── app/corpus/      evidence library: fetch, PDF chunking, BM25 search
│   ├── corpus/          papers/ (PDFs + abstract documents) and manifest.json
│   ├── prompts/         reference analyst, 5 doctors, judge, consensus
│   └── tests/           API contract, engine, ingest, synthetic regression (+ golden snapshot)
├── frontend/            React app: Cases, case detail, Evidence Library, Doctor Panel
├── ml/                  decision tree baseline, E1-E3 results
├── gold_set/            (to fill) hand-labelled cases + clinician plans for the grader
└── schemas/             rule table + panel schemas used by the rule engine
```
