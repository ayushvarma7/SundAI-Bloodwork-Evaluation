# Bloodwork → Action: Guideline-Sourced Follow-Up Plans

**SF × MIT Hack Day: Peptides — Claims vs Evidence** · Sundai Boston · MIT IHQ · Nov 29, 2026
**Track 2 — Blood tests:** *Results to action* + *Graders*

> ⚠️ **Decision support, not medical advice.** This tool flags lab values that cross published guideline thresholds and suggests follow-up to discuss with a clinician. It does not diagnose.

---

## 1. Problem

Track 2 asks for:

- **Results to action** — "agents that take one panel of blood tests and return what to do, ranked and dated, each item sourced to a guideline."
- **Graders** — "when clinicians are asked to create a follow-up plan based on a blood test, their advice often differs. Can you create an agent that is able to solve this problem?"

Our answer: a **guideline rule engine** that turns a cardiometabolic blood panel into a **ranked, dated list of follow-up actions**, with a citation on every item. A **decision tree trained on real data** runs alongside it as a baseline, and we measure **where data and guidelines agree and where they don't**.

## 2. Design principles

1. **Flag + follow-up, not diagnosis.**
   ✅ "Your LDL (195 mg/dL) and ApoB (135 mg/dL) are above guideline thresholds → discuss evaluation for familial hypercholesterolemia and lipid-lowering therapy; retest lipids in 4–12 weeks. *[2018 AHA/ACC Cholesterol Guideline]*"
   ❌ "You have familial hypercholesterolemia."
2. **Guideline rules are the backbone; ML is the comparison.** A citation can attach to a rule ("LDL ≥ 190 → evaluate for FH") but not to a learned tree split. Every user-facing action comes from the rule engine. The tree serves as a benchmark.
3. **Every output is traceable.** Each finding links to a rule ID, which links to the guideline (with section and class/level of evidence) and to supporting PubMed papers.
4. **Deterministic and testable.** The same panel always gives the same plan. That consistency is what the "Graders" bullet is about: clinicians vary, and the rule engine doesn't.

## 3. Scope

### Biomarkers (cardiovascular / cardiometabolic risk)

| Biomarker | Unit(s) | NHANES variable (verify) | Notes |
|---|---|---|---|
| LDL-C | mg/dL (mmol/L × 38.67) | `LBDLDL` (TRIGLY) | Fasting subsample |
| HDL-C | mg/dL | `LBDHDD` (HDL) | Sex-specific thresholds |
| Triglycerides | mg/dL (mmol/L × 88.57) | `LBXTR` (TRIGLY) | Fasting subsample |
| Total cholesterol | mg/dL | `LBXTC` (TCHOL) | |
| ApoB | mg/dL | `LBXAPB` (APOB) | Only in some cycles (≈2005–2016) |
| Lp(a) | mg/dL **or** nmol/L | ❌ not in recent NHANES | **Do not convert** between units; keep separate thresholds |
| hs-CRP | mg/L | `LBXHSCRP` (HSCRP) | 2015–2016 onward; exclude acute values > 10 mg/L |
| HbA1c | % | `LBXGH` (GHB) | |
| Fasting glucose | mg/dL (mmol/L × 18.016) | `LBXGLU` (GLU) | Fasting subsample |

Context fields: age, sex, (optional) on lipid-lowering meds, known diabetes, smoker, systolic BP.

**Candidate dataset:** NHANES **2015–2016 (`_I` files)**. It appears to cover every marker except Lp(a). Before committing, confirm the variable names and fasting-subsample size. Lp(a) is still handled by the rule engine; it just won't appear in the tree comparison.

### Out of scope (say so in the demo)

- Diagnosis, medication dosing, and risk scores that need data we don't collect (e.g., full PCE without BP/smoking).
- Non-cardiometabolic markers (thyroid, CBC, liver, kidney). These are a natural extension.
- Pediatric patients and pregnancy.

## 4. Architecture

```
                         ┌──────────────────────────────┐
Blood panel (JSON/CSV) ─►│ Normalizer (units, validation) │
                         └──────────────┬───────────────┘
                                        │
                ┌───────────────────────┴───────────────────────┐
                ▼                                               ▼
   ┌──────────────────────────┐                  ┌──────────────────────────┐
   │ Rule engine               │                  │ Decision tree (baseline)  │
   │ rules/rule_table.csv      │                  │ ml/ (trained on NHANES)   │
   └────────────┬─────────────┘                  └────────────┬─────────────┘
                │ findings (rule_id, value, threshold)        │ predicted flags
                ▼                                               │
   ┌──────────────────────────┐                                 │
   │ Evidence linker           │  guideline + PubMed/Europe PMC │
   │ evidence/ (cached)        │                                 │
   └────────────┬─────────────┘                                 │
                ▼                                               ▼
   ┌──────────────────────────────────────────────────────────────────┐
   │ Planner: rank by priority + evidence strength, date by retest     │
   │ interval, deduplicate overlapping actions, attach agreement flag  │
   └────────────┬─────────────────────────────────────────────────────┘
                ▼
       ┌────────────────┐           ┌────────────────┐
       │  Doctor view    │           │  Patient view   │
       └────────────────┘           └────────────────┘
```

**Doctor view:** every biomarker with its value, the reference/threshold, which rule fired, the guideline citation (with COR/LOE), supporting papers, and whether the tree and the rules agree.

**Patient view:** a plain-language summary, "questions to ask your doctor," a retest calendar, and a prominent "not a diagnosis" banner.

## 5. Shared contracts (agree on these in the first hour)

Everyone builds against the files in [`schemas/`](schemas/). **The rule table schema is the critical dependency.**

### 5.1 Rule table — [`rules/rule_table.csv`](rules/rule_table.csv)

| Column | Type | Example |
|---|---|---|
| `rule_id` | string, stable | `LDL_190` |
| `biomarker` | enum (see §3) | `ldl_c` |
| `operator` | `>=`, `>`, `<`, `<=`, `between` | `>=` |
| `threshold` | number | `190` |
| `threshold_high` | number (for `between`) | |
| `unit` | string | `mg/dL` |
| `condition` | optional extra predicate | `sex == "F"`, `age >= 20` |
| `finding` | short clinical label | `Severe hypercholesterolemia` |
| `action` | what to discuss/do (clinician phrasing) | `Evaluate for familial hypercholesterolemia; discuss high-intensity statin` |
| `patient_text` | plain-language version | `Your LDL is very high. Ask your doctor whether…` |
| `priority` | `urgent` \| `high` \| `moderate` \| `routine` | `high` |
| `retest_days` | integer | `84` |
| `guideline` | short name | `2018 AHA/ACC Cholesterol Guideline` |
| `guideline_section` | section/recommendation # | `4.2, Rec 1` |
| `cor` / `loe` | class of recommendation / level of evidence | `I` / `B-R` |
| `citation_url` | DOI or URL | `https://doi.org/10.1161/CIR.0000000000000625` |
| `pmids` | `;`-separated, filled in by Bio 2 | `30586774` |
| `status` | `draft` \| `verified` | `draft` |

Rules with `status = draft` are allowed in development, but **only `verified` rules ship in the demo**.

### 5.2 API (backend)

```
POST /analyze
  body:    Panel           (schemas/panel.schema.json)
  returns: Plan            (schemas/plan.schema.json)

GET  /rules                → all rules
GET  /rules/{rule_id}      → rule + evidence (guideline + papers)
GET  /patients/demo        → sample panels for the demo
GET  /health
```

A `Plan` contains `findings[]` (each with `rule_id`, `biomarker`, `value`, `threshold`, `tree_agrees`) and `actions[]` (each with `rank`, `priority`, `action`, `patient_text`, `due_date`, `rule_ids[]`, `citations[]`), plus `disclaimer`.

### 5.3 Ranking and dating

1. Sort by `priority` (urgent > high > moderate > routine).
2. Then by evidence strength (COR I > IIa > IIb, LOE A > B > C).
3. Then by how far the value is past the threshold (relative exceedance).
4. `due_date = panel_date + retest_days`. When several rules trigger the same retest (e.g., a lipid panel), merge them into one action and use the **earliest** date.

## 6. Team and ownership

| Person | Role | Folder | Owns |
|---|---|---|---|
| Bioinfo 1 | Clinical rules | [`rules/`](rules/) | Choose guidelines, write and verify the rule table |
| Bioinfo 2 | Evidence + gold set | [`evidence/`](evidence/), [`gold_set/`](gold_set/) | PubMed/Europe PMC papers per rule; hand-labeled test cases |
| ML | Baseline + evaluation | [`ml/`](ml/) | NHANES cleaning, tree training, rule-vs-tree comparison, gold-set scoring |
| CS 1 | Backend | [`backend/`](backend/) | Normalizer, rule engine, planner, API, evidence cache |
| CS 2 | Frontend | [`frontend/`](frontend/) | Doctor + patient views, demo flow |
| Everyone | Demo | [`demo/`](demo/) | Sample patients, pitch, rehearsal |

Each folder has its own README with tasks, inputs/outputs, and a definition of done.

## 7. Timeline (demos at 6:30)

| Time | Phase | Exit criteria |
|---|---|---|
| **10:30–11:30** | Lock scope | Biomarkers fixed; dataset confirmed (ask organizers whether there is Track 2 starter data); `schemas/` agreed; guideline list chosen; 3 mock patients exist |
| **11:30–1:00** | Build I | Bio 1: ≥10 draft rules. Bio 2: search strategy works for 2 rules; 5 gold cases. ML: NHANES merged and cleaned. CS 1: `/analyze` returns findings from CSV. CS 2: UI skeleton on mock JSON |
| 1:00 | Lunch | Quick sync: any schema changes? |
| **1:30–2:30** | Build II | Rules → `verified`; PMIDs attached; tree trained; evidence endpoint cached; both views render |
| **2:30–4:30** | Integrate | End to end on 3 demo patients; tree predictions wired into `tree_agrees`; ≥20 gold cases |
| **4:30–5:30** | Evaluate + fix | Gold-set score; rule-vs-tree agreement report; fix the top failures |
| **5:30–6:30** | Polish | Freeze the code at 6:00; pitch deck; two full rehearsals |

**Sync points:** 11:30, 1:00, 2:30, 4:30, 5:30, at 5 minutes each. At every sync, anyone can raise a schema change; otherwise the schema is frozen.

## 8. Evaluation

| What | How | Owner |
|---|---|---|
| **Gold-set accuracy** | For each gold case, compare predicted vs expected actions: precision / recall / F1 on the action set, exact match on retest interval, and top-1 priority match | ML + Bio 2 |
| **Rule ↔ tree agreement** | On held-out NHANES: Cohen's κ and a confusion matrix per flag; list the disagreements by biomarker range | ML |
| **Consistency (Graders)** | Run the same panel N times or with reordered input → identical plan (trivially true for rules, which is the point); stretch: score an external plan (clinician or LLM) against the rule engine | ML + CS 1 |
| **Traceability** | % of actions with ≥1 guideline citation (target 100%) and with ≥1 PMID | Bio 2 |

**Expected honest limitations to report:**

- The tree is likely to disagree on **borderline** values and on people already on statins (treated LDL looks "normal" but risk is high, which confounds the training data).
- Lp(a) is not in recent NHANES, so it can't be part of the tree comparison.
- The gold set is small and labeled by our own team, not by independent clinicians.

## 9. Demo story (≈4 min)

1. **Hook (20s):** "Two doctors, same blood panel, different plans. Ours gives the same plan every time, and every line has a citation."
2. **Patient A, high risk (60s):** LDL 210 and Lp(a) high → doctor view → click the finding → guideline + papers.
3. **Patient B, borderline (60s):** HbA1c 6.0, TG 180 → patient view → retest calendar. Show the tree **disagreeing** here.
4. **Patient C, normal (20s):** routine retest only, which shows the tool doesn't over-flag.
5. **Results (40s):** gold-set F1, rule↔tree κ, 100% citation coverage.
6. **Limitation + next steps (20s).**

## 10. Open questions (resolve by 11:30)

- [ ] Do the organizers provide Track 2 starter data or a gold set? (The event mentions "starter repos … and a gold set to score against.")
- [ ] Final guideline list (Bio 1 decides): e.g., 2018 AHA/ACC Cholesterol, ADA Standards of Care (current year), 2019 ESC/EAS Dyslipidaemia, 2022 EAS Lp(a) consensus, AHA/ACC 2019 Primary Prevention.
- [ ] NHANES cycle and exact variable list confirmed (ML).
- [ ] Tree label: outcome-based (self-reported CVD / linked mortality) vs rule-distillation (see [`ml/README.md`](ml/README.md)).
- [ ] Stack: FastAPI + React (Vite), or Streamlit if time is short.

## 11. Repository layout

```
.
├── README.md            ← this plan
├── schemas/             shared contracts (panel, plan, rule table)
├── rules/               Bioinfo 1: guideline rule table + sources
├── evidence/            Bioinfo 2: PubMed/Europe PMC retrieval + cache
├── gold_set/            Bioinfo 2: hand-labeled test cases
├── ml/                  ML: NHANES pipeline, decision tree, evaluation
├── backend/             CS 1: rule engine, planner, API
├── frontend/            CS 2: doctor + patient views
├── demo/                sample patients, pitch, script
└── data/                local datasets (raw/ is git-ignored)
```

## 12. Quick start

_To be filled in once backend/frontend are scaffolded._

```bash
# backend
cd backend && python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
uvicorn app.main:app --reload

# frontend
cd frontend && npm install && npm run dev
```
