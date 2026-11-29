# frontend/: React dashboard

**Owner:** Dev B · **Build instructions:** [`PLAN.md`](PLAN.md), executed top to bottom · **Interface:** [`../contracts/openapi.yaml`](../contracts/openapi.yaml)

Screens: Home · Cases (upload any JSON) · Case detail (doctor view / patient view / evidence with click-through to the PDF page) · Evidence Library · Doctor Panel (5 doctor styles, leaderboard, agreement heatmap, per-case comparison).

Develop against mocks (`VITE_USE_MOCKS=true`, the default in `.env.development`), which serve `contracts/examples/*.json`. Switch to the real backend at checkpoint C1.
Run it from the repo root: `make dev` → http://localhost:5173

## Commands

| Command | What it does |
|---|---|
| `npm install` | Install dependencies (first time) |
| `npm run dev` | Start the dev server on http://localhost:5173 (proxies `/api` to `localhost:8000`) |
| `npm run build` | Typecheck + production build (must pass with zero TS errors before every commit) |
| `npm run gen:types` | Regenerate `src/api/schema.d.ts` from `../contracts/openapi.yaml` |

**Mock mode:** `.env.development` sets `VITE_USE_MOCKS=true`, so the app serves `contracts/examples/*.json` with a 300 ms delay and shows a "MOCK DATA" badge. Set it to `false` to talk to the real backend.

TypeScript is pinned to 5.9 because `openapi-typescript` does not yet support TypeScript 7.

## Streamlit demo (rule engine + grader)

```bash
source .venv/bin/activate   # repo root venv with backend deps + streamlit
streamlit run frontend/app.py   # http://localhost:8501
```

Tabs: **Doctor** (values vs threshold zones, ranked cited actions with trigger/values/papers, ADA vs USPSTF), **Patient** (plain language, retest calendar, questions to ask), **Grader** (Patient C's two clinician plans side by side, per-item marks; paste any plan when `ANTHROPIC_API_KEY` is set), **Results** (E1–E3 headline numbers and charts). It imports `backend/app/guideline` directly, so no server is needed.
