# Bloodwork → Action: Guideline-Sourced Diabetes Follow-Up Plans

**SF × MIT Hack Day: Peptides — Claims vs Evidence** · Sundai Boston · MIT IHQ · Nov 29, 2026
**Track 2 — Blood tests:** *Results to action* + *Graders*

> ⚠️ **Decision support, not medical advice.** This tool flags lab values that cross published guideline thresholds and suggests follow-up to discuss with a clinician. It does not diagnose. A single lab result is never a diagnosis.

---

## 1. Problem

Track 2 asks for:

- **Results to action** — "agents that take one panel of blood tests and return what to do, ranked and dated, each item sourced to a guideline."
- **Graders** — "when clinicians are asked to create a follow-up plan based on a blood test, their advice often differs. Can you create an agent that is able to solve this problem?"

Our answer, focused on **type 2 diabetes and prediabetes**:

1. A **guideline rule engine**, built mainly on the **ADA Standards of Care**, that turns a glycemic + cardiometabolic panel into a **ranked, dated list of follow-up actions** with a citation on every item.
2. A **decision tree trained on NHANES** as a data-driven baseline, compared against the guideline rules.
3. **Evidence that advice really does vary.** NHANES records what participants were *actually told* by their doctors (prediabetes diagnosis, A1c goal, tests done). We compare that against what the guideline says should have happened.

## 2. Why diabetes (feasibility check)

| Question | Answer |
|---|---|
| Are the guideline thresholds crisp and lab-based? | ✅ Yes. ADA defines diabetes and prediabetes directly from HbA1c and fasting glucose, says when to confirm with a repeat test, and sets retest intervals (yearly for prediabetes, every 3 years for normal results with risk factors, every 3–6 months for A1c in known diabetes) |
| Is the core data in NHANES? | ✅ HbA1c (`LBXGH`, ~9.7k people), fasting glucose (`LBXGLU`, ~4.7k in the fasting subsample), lipids, BP, BMI, waist, demographics |
| Is there something to compare the rules against? | ✅ `P_DIQ` has *doctor told you have diabetes* (`DIQ010`), *ever told prediabetes* (`DIQ160`), *blood test in past 3 years* (`DIQ180`), medications, *last A1c*, and *what the doctor says your A1c should be* (`DIQ291`) |
| Does it fit "Graders"? | ✅ ADA and USPSTF disagree on who to screen. NHANES lets us measure how many people with lab-defined prediabetes were **never told**. `DIQ291` shows patients being given **different A1c goals** |
| Risks | Single time-point labs (we can't confirm with a repeat test), a small fasting subsample, and circularity if the tree is given HbA1c/FPG to predict an A1c/FPG-defined label (avoided in §8) |

**Verdict: feasible, and it's a stronger story than general CV risk.** The thresholds are cleaner, there's a built-in "what were people actually told" comparison, and the guidelines disagree with each other in places we can demo.

## 3. Design principles

1. **Flag + follow-up, not diagnosis.**
   ✅ "Your HbA1c (6.8%) is above the ADA threshold of 6.5%. A single result needs confirmation: repeat the test within ~2–4 weeks and discuss with your doctor. *[ADA Standards of Care, §2]*"
   ❌ "You have diabetes."
2. **Guideline rules are the backbone; ML is the comparison.** Every user-facing action comes from a cited rule. The tree serves as a benchmark.
3. **Every output is traceable:** finding → rule ID → guideline section (+ evidence grade) → PubMed papers.
4. **Deterministic.** The same panel always gives the same plan, which is the answer to the "Graders" problem.

## 4. Scope

### 4.1 Patient pathways

The rule engine branches on whether the patient has **known diabetes**:

| Pathway | Who | Example actions |
|---|---|---|
| **A. Screening / detection** | No known diabetes | Confirm a diabetes-range result with a repeat test · prediabetes → lifestyle program, retest yearly · normal → retest in 3 years if risk factors |
| **B. Known diabetes, monitoring** | `has_diabetes = true` | A1c above goal → discuss treatment, retest in 3 months · at goal → retest in 6 months · annual kidney (UACR + eGFR), lipid, and BP checks |
| **Safety** | Anyone | Very high glucose / A1c → prompt clinical contact |

### 4.2 Inputs

| Input | Unit | NHANES var (file) | Role |
|---|---|---|---|
| HbA1c | % | `LBXGH` (P_GHB) | **Core** |
| Fasting glucose | mg/dL | `LBXGLU` (P_GLU, fasting) | **Core** |
| LDL-C | mg/dL | `LBDLDL` (P_TRIGLY, fasting) | Diabetes CV risk (ADA §10) |
| Triglycerides | mg/dL | `LBXTR` (P_TRIGLY, fasting) | Metabolic risk |
| HDL-C | mg/dL | `LBDHDD` (P_HDL) | Metabolic risk |
| Total cholesterol | mg/dL | `LBXTC` (P_TCHOL) | Context |
| Urine albumin/creatinine ratio | mg/g | `URDACT` (P_ALB_CR) | Kidney (ADA §11) *(add this file)* |
| Serum creatinine → eGFR | mg/dL | `LBXSCR` (P_BIOPRO) | Kidney; eGFR via CKD-EPI 2021 (race-free) *(add this file)* |
| Fasting insulin | µU/mL | `LBXIN` (P_INS) | Optional: HOMA-IR context only, no guideline threshold |
| Systolic / diastolic BP | mmHg | `BPXOSY1-3` / `BPXODI1-3` (P_BPXO) | Mean of the readings; ADA target <130/80 |
| BMI, waist | kg/m², cm | `BMXBMI`, `BMXWAIST` (P_BMX) | Screening eligibility; metformin consideration |
| Age, sex, race/ethnicity | | `RIDAGEYR`, `RIAGENDR`, `RIDRETH3` (P_DEMO) | Screening criteria. Race is used **only** for the ADA Asian-American BMI cut-off (≥23) |
| Smoking | | P_SMQ | Risk factor |
| Known diabetes / meds | | `DIQ010`, `DIQ050`, `DIQ070` (P_DIQ) | Pathway switch |

**Dropped from the CV plan:** ApoB and Lp(a) (not in this dataset). hs-CRP (`LBXHSCRP`) is kept only as optional context, since ADA gives no threshold for it.

**Dataset:** NHANES **2017–March 2020 pre-pandemic** (`P_` files), via the starter repo below (§4.4).

### 4.4 Dataset: `lab-action-datasets` (starter repo)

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

**Missing; add these from the same source** (`ml/prepare_nhanes.py`): BMI + waist (`P_BMX`), BP (`P_BPXO`), smoking (`P_SMQ`), the extra `P_DIQ` questions (`DIQ291` A1c goal, `DIQ275`, `DIQ180`, `DIQ360`, `DID341`), and pregnancy (`RIDEXPRG` in `P_DEMO`).

**Key counts (unweighted):**
- 1,423 have diagnosed diabetes; of these, 647 have A1c ≥ 7 and 457 have UACR ≥ 30.
- **2,185 have prediabetes-range A1c without a diabetes diagnosis, and only 412 (19%) were ever told they had prediabetes.**
- 285 have diabetes-range A1c but no diagnosis.

**It's also an Autolab "hill"** (`lab-to-action`): a train/held-out split predicting 8 "usual care" labels, including `told_prediabetes` and `rx_metformin`, scored by macro AUROC (best reported score 0.79). These labels record **what doctors did, not what the guideline says**. We use them as a comparison, not as ground truth.

### 4.3 Out of scope (say so in the demo)

- Type 1 diabetes, gestational diabetes, pregnancy (`RIDEXPRG`), and anyone under 18.
- Medication selection and dosing. We say "discuss treatment options," never "start drug X at Y mg."
- OGTT, which isn't in this NHANES cycle.

## 5. Architecture

```
                         ┌──────────────────────────────────────┐
Blood panel + context ──►│ Normalizer: units, eGFR, BP mean,     │
                         │ pathway (known diabetes or not)       │
                         └──────────────────┬───────────────────┘
                                            │
                ┌───────────────────────────┴──────────────────────────┐
                ▼                                                      ▼
   ┌───────────────────────────┐                       ┌──────────────────────────────┐
   │ Rule engine                │                       │ Decision tree (baseline)      │
   │ rules/rule_table.csv       │                       │ ml/: trained on NHANES        │
   │ ADA (+ USPSTF, KDIGO)      │                       │ non-glycemic features → risk  │
   └────────────┬──────────────┘                       └──────────────┬───────────────┘
                │ findings                                             │ risk + path
                ▼                                                      │
   ┌───────────────────────────┐                                       │
   │ Evidence linker (cached)   │  guideline + PubMed / Europe PMC     │
   └────────────┬──────────────┘                                       │
                ▼                                                      ▼
   ┌────────────────────────────────────────────────────────────────────────────┐
   │ Planner: rank (priority → evidence grade → exceedance), date (retest days), │
   │ merge duplicate retests, attach tree agreement                              │
   └────────────┬───────────────────────────────────────────────────────────────┘
                ▼
       ┌────────────────┐          ┌────────────────┐
       │  Doctor view    │          │  Patient view   │
       └────────────────┘          └────────────────┘
```

**Doctor view:** every value against its threshold, which rule fired, the guideline section + evidence grade, supporting papers, tree vs rule agreement, and **an ADA vs USPSTF comparison** where the two differ.

**Patient view:** a plain-language summary, "questions to ask your doctor," a retest calendar, and a "not a diagnosis" banner.

## 6. Rule set (draft; Bioinfo 1 verifies every line against the source)

| Rule ID | Pathway | Trigger | Action | Priority | Retest | Source |
|---|---|---|---|---|---|---|
| `GLY_SAFETY` | any | A1c > 10% **or** FPG ≥ 300 | Prompt clinical contact | urgent | 0–7 d | ADA §9 (pharmacologic algorithm) |
| `DM_RANGE_BOTH` | A | A1c ≥ 6.5 **and** FPG ≥ 126 (same sample) | Two tests above threshold → schedule a visit to discuss evaluation | high | 14 d | ADA §2 |
| `DM_RANGE_A1C` / `DM_RANGE_FPG` | A | Only one test ≥ threshold | Repeat the test to confirm | high | 14–28 d | ADA §2 |
| `DM_DISCORDANT` | A | One test in diabetes range, the other below | Repeat the test that was above threshold | high | 14–28 d | ADA §2 |
| `PRE_A1C` / `PRE_FPG` | A | A1c 5.7–6.4 / FPG 100–125 | Lifestyle program (DPP); retest yearly | moderate | 365 d | ADA §2, §3 |
| `PRE_METFORMIN` | A | Prediabetes **and** BMI ≥ 35 **and** age < 60 | Ask about metformin for prevention | moderate | 365 d | ADA §3 |
| `NORMAL_RESCREEN` | A | Normal **and** (age ≥ 35 **or** BMI ≥ 25 [≥ 23 Asian] + risk factor) | Rescreen in 3 years | routine | 1095 d | ADA §2; USPSTF 2021 |
| `DM_A1C_ABOVE_GOAL` | B | A1c ≥ 7 | Discuss treatment adjustment | high | 90 d | ADA §6 |
| `DM_A1C_AT_GOAL` | B | A1c < 7 | Continue; retest | routine | 180 d | ADA §6 |
| `DM_UACR` | B | UACR ≥ 30 mg/g | Repeat to confirm (2 of 3 over 3–6 mo); discuss kidney protection | high | 90 d | ADA §11; KDIGO 2022 |
| `DM_EGFR` | B | eGFR < 60 | Discuss kidney evaluation | high | 90 d | ADA §11 |
| `DM_LDL` | B | Age 40–75 and LDL ≥ 70 | Discuss statin therapy / intensity | moderate | 84 d | ADA §10 |
| `DM_BP` | B | Mean BP ≥ 130/80 | Discuss BP management | moderate | 30 d | ADA §10 |
| `TG_SEVERE` | any | TG ≥ 500 | Evaluate secondary causes; pancreatitis risk | high | 30 d | ADA §10; 2018 AHA/ACC |
| `METSYN` | A | ≥ 3 of: waist, TG ≥ 150, low HDL, BP ≥ 130/85, FPG ≥ 100 | Flag metabolic syndrome cluster; lifestyle | moderate | 365 d | Harmonized criteria 2009 |

The retest intervals of 14–28 d are **team judgment** (ADA says to repeat "without delay"). Label them that way in `notes.md`.

## 7. Shared contracts (agree on these in the first hour)

These are in [`schemas/`](schemas/): `panel.schema.json`, `plan.schema.json`, and `rule_table.schema.md`.

```
POST /analyze             Panel → Plan
GET  /rules               all rules
GET  /rules/{rule_id}     rule + guideline + papers
GET  /patients/demo       demo panels
GET  /compare/{patient}   ADA vs USPSTF screening verdicts (Graders view)
GET  /health
```

**Ranking:** priority (urgent > high > moderate > routine) → evidence grade (ADA A > B > C > E) → relative exceedance.
**Dating:** `due_date = panel_date + retest_days`. Duplicate retests (e.g., A1c from two rules) merge into one action with the **earliest** date.

## 8. ML + evaluation plan

We avoid circularity: **the tree never sees HbA1c or FPG when predicting a label defined by HbA1c/FPG.**

| # | Experiment | Data | Result to show |
|---|---|---|---|
| **E1** | **"Who should get tested?"** The tree predicts lab-defined dysglycemia (A1c ≥ 5.7 or FPG ≥ 100) from **non-glycemic** features (age, BMI, waist, BP, TG, HDL, sex, race/eth, smoking). Compare it against the **ADA screening criteria** and the **USPSTF 2021 criteria** | All adults (A1c) / fasting subsample | Sensitivity / specificity for each; κ between tree, ADA, and USPSTF; the people each one misses |
| **E2** | **The undiagnosed gap.** Of people with lab-defined prediabetes or diabetes, what share were **never told** (`DIQ010` ≠ 1, `DIQ160` ≠ 1)? | Weighted (`WTMECPRP` / `WTSAFPRP`) | "Our tool would have flagged X% of US adults who were never told," which is the headline number |
| **E3** | **The "Graders" evidence.** Among people with diagnosed diabetes: how A1c goals told by doctors vary (`DIQ291`), and care-process gaps vs ADA (A1c checked this year `DIQ275`, eye exam `DIQ360`, foot check `DID341`) | P_DIQ | A chart showing that real-world advice varies, and the rule engine gives a single cited answer |
| **E4** | **Gold-set accuracy** of the full system | `gold_set/` | Action-set F1, exact match on retest interval, top-priority match |

**Expected limitations to report:** single time-point labs (no confirmation, so results are "lab-defined" and not diagnoses); self-report recall bias; a small fasting subsample (~4.5k); NHANES pre-pandemic weights need the right weight variable for each analysis; a gold set labeled by our own team.

## 9. Team and ownership

| Person | Role | Folder | Owns |
|---|---|---|---|
| Bioinfo 1 | Clinical rules | [`rules/`](rules/) | Verify §6 against ADA / USPSTF / KDIGO; fill section numbers and evidence grades |
| Bioinfo 2 | Evidence + gold set | [`evidence/`](evidence/), [`gold_set/`](gold_set/) | PubMed papers per rule; 25 hand-labeled cases |
| ML | Baseline + evaluation | [`ml/`](ml/) | NHANES merge, E1–E4 |
| CS 1 | Backend | [`backend/`](backend/) | Normalizer (eGFR, BP mean), rule engine, planner, API |
| CS 2 | Frontend | [`frontend/`](frontend/) | Doctor/patient views, ADA-vs-USPSTF panel, results page |
| Everyone | Demo | [`demo/`](demo/) | Patients, pitch, rehearsal |

## 10. Timeline (demos at 6:30)

| Time | Phase | Exit criteria |
|---|---|---|
| **10:30–11:30** | Lock scope | Diabetes scope agreed; schemas frozen; rule list (§6) accepted; `P_ALB_CR` + `P_BIOPRO` added to the download list; 3 mock patients |
| **11:30–1:00** | Build I | Bio 1: all §6 rules drafted in CSV. Bio 2: papers for 3 rules + 8 gold cases. ML: NHANES merged, adults ≥ 18, pregnant excluded. CS 1: `/analyze` on CSV. CS 2: UI on mock JSON |
| 1:00 | Lunch + sync | Any schema changes? |
| **1:30–2:30** | Build II | Rules verified; E1 tree trained; E2 number computed; evidence cache; both views render |
| **2:30–4:30** | Integrate | End to end on demo patients; tree risk shown in the UI; ADA vs USPSTF panel; ≥ 20 gold cases; E3 chart |
| **4:30–5:30** | Evaluate + fix | E4 gold-set score; fix the top failures |
| **5:30–6:30** | Polish | Freeze code at 6:00; pitch; two rehearsals |

## 11. Demo story (≈ 4 min)

1. **Hook (20s):** "X% of US adults with prediabetes-range labs were never told. When they are told, the advice depends on which doctor and which guideline. *[E2 + E3 numbers]*"
2. **Patient A: undiagnosed, diabetes range (60s).** A1c 7.1 + FPG 142, no diagnosis → "two tests above threshold, schedule a visit" → click through to ADA §2 + papers.
3. **Patient B: borderline, the guidelines disagree (60s).** Age 42, Asian American, BMI 24, A1c 5.9 → ADA would screen (BMI ≥ 23) but USPSTF wouldn't (BMI < 25). Show the tree's view, then the patient view.
4. **Patient C: known diabetes, above goal (40s).** A1c 8.4, UACR 45, BP 138/84 → ranked plan: A1c retest at 3 mo, kidney confirmation, BP discussion.
5. **Results (40s):** gold-set F1, the E1 comparison (tree vs ADA vs USPSTF), 100% citation coverage.
6. **Limitation (20s):** single time-point labs; not a diagnosis.

## 12. Open questions (resolve by 11:30)

- [x] Starter data: `lab-action-datasets` (§4.4). It has usual-care labels but no guideline gold set, so we still hand-label `gold_set/`.
- [ ] Do we submit our tree to the `lab-to-action` hill? If yes, exclude `heldout_seqn.csv` from training.
- [ ] Confirm the `DIQ291` code labels against the CDC codebook (counts are in `data/README.md` §4).
- [ ] Which ADA Standards edition to cite (the current-year *Diabetes Care* supplement) — Bio 1.
- [ ] Stack: FastAPI + React (Vite), or Streamlit if time is short.

## 13. Repository layout

```
.
├── README.md            ← this plan
├── schemas/             shared contracts (panel, plan, rule table)
├── rules/               Bioinfo 1: diabetes rule table + guideline sources
├── evidence/            Bioinfo 2: PubMed/Europe PMC retrieval + cache
├── gold_set/            Bioinfo 2: hand-labeled test cases
├── ml/                  ML: NHANES pipeline, E1–E4
├── backend/             CS 1: normalizer, rule engine, planner, API
├── frontend/            CS 2: doctor + patient views
├── demo/                demo patients, pitch, script
└── data/                local datasets (raw/ is git-ignored)
```

## 14. Quick start

_To be filled in once backend/frontend are scaffolded._

```bash
cd backend && python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
uvicorn app.main:app --reload

cd frontend && npm install && npm run dev
```
