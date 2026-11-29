# frontend/: React dashboard

**Owner:** Dev B · **Build instructions:** [`PLAN.md`](PLAN.md), executed top to bottom · **Interface:** [`../contracts/openapi.yaml`](../contracts/openapi.yaml)

Screens: Home · Cases (upload any JSON) · Case detail (doctor view / patient view / evidence with click-through to the PDF page) · Evidence Library · Doctor Panel (5 doctor styles, leaderboard, agreement heatmap, per-case comparison).

Develop against mocks (`VITE_USE_MOCKS=true`, the default in `.env.development`), which serve `contracts/examples/*.json`. Switch to the real backend at checkpoint C1.
Run it from the repo root: `make dev` → http://localhost:5173
