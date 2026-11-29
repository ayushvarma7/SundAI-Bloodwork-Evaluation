# frontend/: Doctor + patient views

**Owner:** CS 2 · **Suggested stack:** React + Vite + Tailwind (fallback: Streamlit)

## Screens

1. **Patient picker:** demo patients A/B/C, or paste a panel.
2. **Doctor view**
   - A value table: A1c, FPG, lipids, UACR, eGFR, BP, each with its threshold and a status chip
   - A pathway badge: *Screening* or *Known diabetes*
   - The ranked action list with due dates, priority, rule ID, and evidence grade
   - A click on a finding opens a drawer with the guideline section and link, plus the papers (title, year, study type, PubMed link)
   - The **Guidelines compared** panel: ADA vs USPSTF screening verdicts with reasons, plus the tree's risk score and decision path
3. **Patient view**
   - A "not a diagnosis" banner that is always visible
   - A plain-language summary, "questions to ask your doctor," and a retest timeline
4. **Results page:** E2 headline number, E3 advice-variation chart, E1 comparison table, E4 gold-set score.

## Tasks

- [ ] **(by 1:00)** Skeleton on `src/mock/plan.json` (matching `schemas/plan.schema.json`).
- [ ] **(by 2:30)** Both views plus the evidence drawer working on mock data.
- [ ] **(by 4:30)** Live backend; Guidelines-compared panel.
- [ ] **(by 6:00)** Polish, check readability on the projector, fall back to mock data if the API is down.

## Streamlit demo (current)

```bash
source .venv/bin/activate   # repo root venv with backend deps + streamlit
streamlit run frontend/app.py   # http://localhost:8501
```

Tabs: **Doctor** (values vs threshold zones, ranked cited actions with trigger/values/papers, ADA vs USPSTF), **Patient** (plain language, retest calendar, questions to ask), **Grader** (Patient C's two clinician plans side by side, per-item marks; paste any plan when `ANTHROPIC_API_KEY` is set), **Results** (E1–E3 headline numbers and charts). It imports the backend package directly, so no server is needed.
