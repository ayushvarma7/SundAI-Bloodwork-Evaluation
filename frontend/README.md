# frontend/: Doctor + patient views

**Owner:** CS 2 · **Suggested stack:** React + Vite + Tailwind (fallback: Streamlit)

## Screens

1. **Patient picker / upload:** choose one of the demo patients or paste a panel.
2. **Doctor view**
   - A biomarker table: value, unit, threshold, and a status chip (normal / flagged)
   - The ranked action list with due dates, priority, and the rule ID
   - A click on any finding opens a drawer with the guideline (section, COR/LOE, link) and the supporting papers (title, year, study type, PubMed link)
   - A **rule vs tree** badge on each finding (agree / disagree)
3. **Patient view**
   - A "not a diagnosis" banner that is always visible
   - A plain-language summary (`patient_text`)
   - "Questions to ask your doctor"
   - A retest timeline / calendar
4. **Results page (for the demo):** gold-set score, agreement κ, and the ML figure.

## Tasks

- [ ] **(by 1:00)** Skeleton running on mock JSON (`src/mock/plan.json`, matching `schemas/plan.schema.json`).
- [ ] **(by 2:30)** Both views complete on the mock data, plus the evidence drawer.
- [ ] **(by 4:30)** Switch to the live backend (`VITE_API_URL`).
- [ ] **(by 6:00)** Polish, check that it reads on the projector, run the demo walkthrough, and have a fallback to the mock data if the API is down.

## Definition of done

The 3 demo patients can be clicked through in both views without errors.
