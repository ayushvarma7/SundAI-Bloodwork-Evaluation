# Frontend build plan (Dev B)

Execute this file **top to bottom**. Each milestone has: **Goal → Files → Spec/code → Verify → Done when**. Don't skip a Verify step.

## 0. Rules (read first)

1. **You edit only `frontend/**`.** Never touch `backend/`, `contracts/`, root files, or other team folders.
2. **You never wait for the backend.** Until checkpoint C1 (see `contracts/README.md`), you run with `VITE_USE_MOCKS=true`, serving the JSON in `contracts/examples/`. Those examples are guaranteed to match the real API.
3. **Types come from the contract,** generated from `contracts/openapi.yaml` with `openapi-typescript`. Never hand-write API types, and never add fields the contract doesn't have.
4. **No secrets in the frontend.** The browser never sees the Anthropic key; it only talks to `/api/*`.
5. Every screen shows the disclaimer: *"Decision support only, not medical advice or a diagnosis."*
6. Commit after every milestone: `git add frontend && git commit -m "frontend: F<n> <title>"`. Work on branch `frontend/main` and open PRs into `main`.
7. `npm run build` must pass with **zero TypeScript errors** before every commit.

## 1. Stack (fixed; don't substitute)

| Concern | Choice |
|---|---|
| Build | Vite + React 18 + TypeScript (`react-ts` template) |
| Routing | `react-router-dom` (`BrowserRouter`, `Routes`, `Route`, `Link`, `useParams`, `useNavigate`) |
| Server state | `@tanstack/react-query` v5 |
| Styling | Tailwind CSS v4 via `@tailwindcss/vite` |
| Charts | `recharts` (bar chart only); the heatmap is a plain CSS grid |
| API types | `openapi-typescript` (dev dependency) |
| Utilities | `clsx` |

No component library, no state manager besides React Query plus local `useState`, and no CSS-in-JS.

## 2. Final file tree

```
frontend/
├── PLAN.md  README.md
├── index.html  package.json  tsconfig*.json  vite.config.ts  .env.development
└── src/
    ├── main.tsx                 providers + router
    ├── App.tsx                  routes
    ├── index.css                tailwind import + tokens
    ├── api/
    │   ├── schema.d.ts          GENERATED; never edit
    │   ├── types.ts             friendly aliases over schema.d.ts
    │   ├── client.ts            fetch wrapper (real or mock)
    │   ├── mocks.ts             mock router over contracts/examples
    │   └── hooks.ts             React Query hooks, one per endpoint
    ├── lib/
    │   ├── format.ts            dates, numbers, labels
    │   ├── highlight.ts         find a quote inside chunk text
    │   └── constants.ts         action/target/priority labels and colors
    ├── components/
    │   ├── Layout.tsx  DisclaimerBanner.tsx  HealthPill.tsx
    │   ├── Spinner.tsx  ErrorBox.tsx  EmptyState.tsx  Badge.tsx  Card.tsx  Tabs.tsx
    │   ├── LabTable.tsx  FindingList.tsx  ActionList.tsx  CitationChip.tsx
    │   ├── EvidenceDrawer.tsx  PatientView.tsx  PlanColumn.tsx
    │   ├── JsonDropzone.tsx  PdfUpload.tsx
    │   ├── ProgressBar.tsx  Leaderboard.tsx  CompositeChart.tsx
    │   ├── AgreementHeatmap.tsx  DisagreementTable.tsx  JudgeTable.tsx  ContestedList.tsx
    │   └── DoctorBadge.tsx
    └── pages/
        ├── HomePage.tsx         /
        ├── CasesPage.tsx        /cases
        ├── CaseDetailPage.tsx   /cases/:caseId
        ├── LibraryPage.tsx      /library
        ├── EvaluatePage.tsx     /evaluate
        └── RunDetailPage.tsx    /evaluate/:runId
```

---

## F0. Scaffold (≈30 min)

```bash
# from the repo root
npm create vite@latest frontend-tmp -- --template react-ts
cp -R frontend-tmp/. frontend/          # keeps frontend/PLAN.md and README.md
rm -rf frontend-tmp frontend/src/.gitkeep
cd frontend
npm install
npm install react-router-dom @tanstack/react-query recharts clsx
npm install -D tailwindcss @tailwindcss/vite openapi-typescript
```

`vite.config.ts`:

```ts
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "node:path";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@contracts": path.resolve(__dirname, "../contracts") } },
  server: {
    port: 5173,
    fs: { allow: [".."] },
    proxy: { "/api": { target: "http://localhost:8000", changeOrigin: true } },
  },
});
```

If TypeScript complains about `node:path` or `__dirname`, run `npm i -D @types/node` and add `"types": ["node"]` to `tsconfig.node.json`'s `compilerOptions`.

`.env.development`:

```
VITE_USE_MOCKS=true
```

`package.json` scripts: add these alongside the generated ones.

```json
"gen:types": "openapi-typescript ../contracts/openapi.yaml -o src/api/schema.d.ts",
"typecheck": "tsc -b --noEmit"
```

Then `npm run gen:types`.

`src/index.css`:

```css
@import "tailwindcss";

:root { color-scheme: light; }
body { @apply bg-slate-50 text-slate-900 antialiased; }
```

Also add `"resolveJsonModule": true` to `tsconfig.app.json` `compilerOptions` (it may already be there).

**Verify:** `npm run dev` → `http://localhost:5173` shows the Vite page; `npm run build` passes.

**Done when** `src/api/schema.d.ts` exists and the build is green.

---

## F1. API layer: types, client, mocks, hooks (≈1.5 h)

### `src/api/types.ts`

```ts
import type { components } from "./schema";
type S = components["schemas"];
export type Health = S["Health"];
export type DocumentSummary = S["DocumentSummary"];
export type Chunk = S["Chunk"];
export type SearchHit = S["SearchHit"];
export type PatientCase = S["PatientCase"];
export type CaseSummary = S["CaseSummary"];
export type IngestResponse = S["IngestResponse"];
export type Lab = S["Lab"];
export type Plan = S["Plan"];
export type Finding = S["Finding"];
export type Action = S["Action"];
export type Citation = S["Citation"];
export type Analysis = S["Analysis"];
export type Doctor = S["Doctor"];
export type DoctorPlan = S["DoctorPlan"];
export type JudgeScore = S["JudgeScore"];
export type Disagreement = S["Disagreement"];
export type CaseResult = S["CaseResult"];
export type EvaluationRequest = S["EvaluationRequest"];
export type EvaluationRunSummary = S["EvaluationRunSummary"];
export type EvaluationRun = S["EvaluationRun"];
export type EvaluationReport = S["EvaluationReport"];
export type LeaderboardRow = S["LeaderboardRow"];
export type Priority = S["Priority"];
export type ActionType = S["ActionType"];
export type Target = S["Target"];
```

### `src/api/client.ts`

```ts
import { mockFetch } from "./mocks";

export const USE_MOCKS = import.meta.env.VITE_USE_MOCKS === "true";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  if (USE_MOCKS) return mockFetch<T>(path, init);
  const res = await fetch(path, {
    ...init,
    headers: init?.body instanceof FormData ? init.headers : { "content-type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch { /* not json */ }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const pdfUrl = (docId: string, page?: number | null) =>
  `/api/corpus/documents/${encodeURIComponent(docId)}/pdf${page ? `#page=${page}` : ""}`;
```

### `src/api/mocks.ts`

Import every example (`import health from "@contracts/examples/health.json"`, and so on), then implement `mockFetch(path, init)`:
- wait 300 ms (`await new Promise(r => setTimeout(r, 300))`);
- match `init?.method ?? "GET"` plus `path` against the table below;
- return `structuredClone(<example>)`.

| Method + path | Returns |
|---|---|
| GET `/api/health` | `health` |
| GET `/api/corpus/documents` | `documents` |
| POST `/api/corpus/documents` | `documents[0]` with `doc_id: "up_mock"`, `source: "upload"` |
| GET `/api/corpus/chunks/:id` | `chunk` with `chunk_id` replaced by `:id` |
| POST `/api/corpus/search` | `search_hits` |
| GET `/api/cases` | `cases` |
| POST `/api/cases` | `ingest_response` |
| GET `/api/cases/:id` | `case` (set `case_id` to `:id`) |
| POST `/api/cases/:id/analyze`, GET `/api/cases/:id/analysis` | `analysis` (with `case_id = :id`) |
| GET `/api/doctors` | `doctors` |
| GET `/api/evaluations` | `evaluations` |
| POST `/api/evaluations` | `evaluation_started` |
| GET `/api/evaluations/:id` | `evaluation_running` for the first 2 calls per id (bump `progress.done` on the 2nd), then `evaluation_done` (with `run_id = :id`) |
| anything else | throw `ApiError(404, "mock: no route")` |

Keep a `Map<string, number>` call counter for the running → done simulation.

### `src/api/hooks.ts`

One hook per endpoint, each using `api<T>`. Query keys are fixed strings so invalidation is simple.

| Hook | Kind | Query key | Notes |
|---|---|---|---|
| `useHealth()` | query | `["health"]` | `refetchInterval: 10000` |
| `useDocuments()` | query | `["documents"]` | |
| `useUploadDocument()` | mutation | | `FormData` with `file` and optional `title`; onSuccess → invalidate `["documents"]`, `["health"]` |
| `useChunk(id \| null)` | query | `["chunk", id]` | `enabled: !!id` |
| `useSearch()` | mutation | | body `{query, k}` |
| `useCases()` | query | `["cases"]` | |
| `useIngest()` | mutation | | body = the raw parsed JSON; onSuccess → invalidate `["cases"]` |
| `useCase(id)` | query | `["case", id]` | |
| `useAnalysis(id)` | query | `["analysis", id]` | `retry: false`; a 404 means "not analyzed yet" (not an error) |
| `useAnalyze(id)` | mutation | | onSuccess → `setQueryData(["analysis", id], data)` and invalidate `["cases"]` |
| `useDoctors()` | query | `["doctors"]` | `staleTime: Infinity` |
| `useEvaluations()` | query | `["evaluations"]` | |
| `useStartEvaluation()` | mutation | | onSuccess → invalidate `["evaluations"]`, then navigate to `/evaluate/${run_id}` |
| `useEvaluation(runId)` | query | `["evaluation", runId]` | `refetchInterval: q => ["queued","running"].includes(q.state.data?.status ?? "queued") ? 2000 : false` |

**Verify:** a temporary `<pre>{JSON.stringify(useHealth().data, null, 2)}</pre>` in `App.tsx` shows the mock health JSON.

**Done when** the build is green and the mock data renders.

---

## F2. Shell: layout, navigation, shared components (≈1 h)

`src/main.tsx`: `QueryClientProvider` (defaults: `retry: 1`, `refetchOnWindowFocus: false`) → `BrowserRouter` → `App`.

`src/App.tsx` routes:

```
/                  HomePage
/cases             CasesPage
/cases/:caseId     CaseDetailPage
/library           LibraryPage
/evaluate          EvaluatePage
/evaluate/:runId   RunDetailPage
*                  EmptyState "Page not found" + link home
```

`Layout.tsx`:
- **Top bar:** the app name "Bloodwork → Action"; nav links Home · Cases · Evidence Library · Doctor Panel; `HealthPill` on the right.
- **Below the top bar:** `DisclaimerBanner`, an amber strip reading "Decision support only, not medical advice or a diagnosis. Discuss every result with a licensed clinician."
- **Content:** `max-w-7xl mx-auto px-4 py-6`.
- **Mock mode:** when `USE_MOCKS` is true, show a small gray "MOCK DATA" badge in the top bar.

`HealthPill.tsx` (from `useHealth`), in priority order:
- red "Backend offline" if the query errored;
- amber "Mock LLM" if `mock_llm`;
- amber "Building evidence index…" if `!index_ready`;
- otherwise green `"{corpus_documents} papers · {model}"`.

Shared components (all small, Tailwind only):

| Component | Spec |
|---|---|
| `Card` | `rounded-xl border border-slate-200 bg-white p-4 shadow-sm`; optional `title` and `actions` slots |
| `Badge` | props `color: "slate"\|"red"\|"amber"\|"green"\|"blue"\|"violet"` |
| `Tabs` | controlled: `tabs: {id,label}[]`, `value`, `onChange` |
| `Spinner` | animated ring + optional label |
| `ErrorBox` | red card showing `error.message`, plus an optional `onRetry` button |
| `EmptyState` | icon-less centered title, text and optional action |
| `DoctorBadge` | colored dot (`doctor.color`) + name |

`src/lib/constants.ts`:
- `PRIORITY_STYLE`:

  | Priority | Badge color | Label |
  |---|---|---|
  | `urgent` | red | "Urgent" |
  | `high` | amber | "High" |
  | `moderate` | blue | "Moderate" |
  | `routine` | slate | "Routine" |
- `ACTION_LABEL`: a human label for each `ActionType`, e.g. `REPEAT_TEST` → "Repeat test".
- `TARGET_LABEL`: a human label for each `Target`, e.g. `hba1c` → "HbA1c", `uacr` → "Urine albumin (UACR)", `diabetes_prevention_program` → "Diabetes prevention program".
- `STATUS_STYLE` for finding status: normal → green, borderline → amber, abnormal → red, critical → red bold, unknown → slate.
- `LAB_LABEL`: `hba1c` → "HbA1c", `fasting_glucose` → "Fasting glucose", `ldl_c` → "LDL-C", `hdl_c` → "HDL-C", `uacr` → "UACR", `egfr` → "eGFR", and so on. Fall back to the raw name with `_` replaced by spaces.

`src/lib/format.ts`:
- `fmtDate(iso)` → "Dec 13, 2026" (`toLocaleDateString("en-US", {month:"short", day:"numeric", year:"numeric"})`);
- `fmtDays(n)` → "in 2 weeks" / "in 3 months" / "in 1 year" / "ongoing" for null;
- `pct(x)` → "87%";
- `num(x, d=1)`;
- `usd(x)` → "$0.41".

**Done when** all routes render inside the layout (pages can be placeholders) and the nav highlights the active page.

---

## F3. Home page (≈30 min)

`HomePage.tsx`:
- **Hero card:** "Turn a blood panel into a ranked, dated, evidence-cited follow-up plan, then see how five different doctor styles disagree." Buttons: "Open cases" → `/cases`; "Run doctor panel" → `/evaluate`.
- **Three stat cards:**
  - papers indexed (`health.corpus_documents`, with `corpus_chunks` as a subtitle);
  - cases (`useCases().data.length`);
  - evaluation runs (`useEvaluations().data.length`).
- **"How it works":** 4 numbered steps (Upload JSON → Retrieve evidence from papers → Plan with citations → Five doctors + judge + consensus).
- If `!health.index_ready`: an amber card "The evidence library is being built from open-access papers. This takes a few minutes on first start."

---

## F4. Cases list + JSON upload (≈1 h)

`CasesPage.tsx`:
- **Left (2/3): the case list.** A table with columns Label · Source · Labs (`n_labs`) · Analyzed (✓ badge) · Added (`fmtDate`). A row click goes to `/cases/:id`. Loading → `Spinner`; error → `ErrorBox`; empty → `EmptyState` "No cases yet: upload the data team's JSON".
- **Right (1/3): `JsonDropzone`.**
  - A textarea (monospace, 12 rows) plus an "or choose a .json file" file input that reads the file into the textarea.
  - A "Load example" button fills the textarea with `contracts/examples/case_input_freeform.json`, pretty-printed (import it).
  - The "Upload" button parses the JSON client-side. On a parse error, show an inline red message with the error text and don't call the API. Otherwise `useIngest().mutate(parsed)`.
  - On success, show a green card "Added N case(s)" listing each new label as a link, and show `warnings` as an amber list.
  - On an API error, show `ErrorBox` with the `detail`.
- **Accepted shapes** (render this hint text under the textarea): "Any JSON works: one patient object, an array, or {\"cases\": [...]}. Unknown fields are kept."

---

## F5. Case detail: doctor view, patient view, evidence (≈2.5 h). The core screen.

`CaseDetailPage.tsx` with `const { caseId } = useParams()`.

**Header:** the case label (h1); source and panel date (or "No panel date: due dates count from today"); a patient chips row (age · sex · BMI · BP `sbp/dbp` · "Known diabetes" badge if `has_diabetes`).

**Left column (1/3):**
- **`LabTable`:** columns Lab · Value · Unit. Show `LAB_LABEL[name]`, with `raw_name` in small gray text when it differs. If an analysis exists, color each row by the status of the matching finding (match `finding.biomarker === lab.name`).
- **Collapsible "Additional fields":** `case.extra` as a key/value list. Hide it when empty.
- **"Expected actions (gold)":** if present, a list of `ACTION_LABEL · TARGET_LABEL · fmtDays`.

**Right column (2/3):**
- **No analysis** (`useAnalysis` returned 404): an `EmptyState` with a primary button "Analyze with evidence". On click, `useAnalyze(caseId).mutate()`. While pending, show a `Spinner` with "Retrieving evidence and writing plan… (up to a minute)" and disable the button.
- **Analysis present:**
  - `Tabs`: **Doctor view** | **Patient view** | **Evidence used (N)**, plus a "Re-run" ghost button on the right.
  - **Doctor view:**
    - a summary paragraph inside a `Card`;
    - `ActionList`: an ordered list where each row shows
      - a rank circle;
      - a priority `Badge`;
      - `ACTION_LABEL · TARGET_LABEL` in bold (plus `target_detail` if any);
      - the `description`;
      - "Due {fmtDate(due_date)} ({fmtDays})", or "Ongoing";
      - the `rationale` in gray;
      - a row of `CitationChip`s;
    - `FindingList`: a compact grid with biomarker · value · status badge · interpretation · chips;
    - an "Uncertainty" card holding `uncertainty_notes`;
    - a validation footer: "Citations valid: pct(citation_validity) · Actions cited: pct(citation_coverage)". If `diagnostic_language_hits.length`, show a red badge "Diagnostic language detected" with the phrases in a tooltip.
  - **Patient view (`PatientView`):**
    - a large readable card with `patient_message` (text-lg);
    - "Your next steps": the actions as a simple timeline, sorted by `due_date` (nulls last); each item shows the date and the plain description, without codes;
    - "Questions to ask your doctor": one question per action, generated client-side as `"Should I ${ACTION_LABEL.toLowerCase()} for ${TARGET_LABEL}, and when?"`;
    - the disclaimer again at the bottom in bold.
  - **Evidence used:** `analysis.evidence` grouped by `doc_title`. Each chunk shows its page number, the first 300 characters, and an "Open" link that opens the `EvidenceDrawer` for that chunk.

**`CitationChip`:** a pill reading `"p.{page} · {doc_title truncated to 28 chars}"`, colored green if `valid === true`, red with a ⚠ if `valid === false`, and gray if null. Clicking it opens the `EvidenceDrawer` with `{chunkId, quote}`.

**`EvidenceDrawer`:**
- A right-side panel (`fixed inset-y-0 right-0 w-full max-w-xl`) with a backdrop. It closes on Esc or a backdrop click.
- Get the chunk from `analysis.evidence` if present; otherwise fetch it with `useChunk(chunkId)`.
- Show the doc title, the page, and the chunk text with the quote **highlighted** (`<mark>`) using `lib/highlight.ts`.
- If no highlight is found, show the quote separately in a gray box headed "Quoted by the model (not found verbatim)".
- A button "Open PDF at page N" → `window.open(pdfUrl(doc_id, page_start), "_blank")`.

**`lib/highlight.ts`:** `findQuote(text, quote): [start, end] | null`.
- Normalize both strings: lowercase, `≥` → `>=`, unicode dashes → `-`, collapse whitespace. Keep an index map from the normalized string back to the original.
- Try an exact `indexOf` first.
- Then fall back to the longest run of the first 8 words of the quote.
- Return the original-string offsets.

**Done when**, in mock mode:
- `/cases/demo-a` shows the labs, the ranked actions with due dates, and both tabs;
- clicking a citation opens the drawer with the highlighted quote;
- "Open PDF" builds the correct URL.

---

## F6. Evidence Library (≈1 h)

`LibraryPage.tsx`:
- **`PdfUpload` card:** a file input (`accept="application/pdf"`) plus an optional title input, and an "Add to library" button that uses `useUploadDocument`. On success, show a toast-like green line "Indexed: {title} ({n_chunks} chunks)".
- **Search card ("Test retrieval"):** a query input + k select (5/8/12) → `useSearch`. Show the results as a list: score (2 decimals), doc title, page, and the chunk text truncated to 400 characters with an "Open" link to the drawer.
- **Documents table:** Title (link → `pdfUrl(doc_id)` in a new tab) · Year · Journal · Pages · Chunks · Source badge (`pmc` = blue "PubMed Central", `upload` = violet "Uploaded").
- The empty state when `index_ready` is false: "Building the library from open-access papers…"

---

## F7. Doctor Panel: start runs (≈1 h)

`EvaluatePage.tsx`:
- **"The five doctors" card:** a grid of 5 cards from `useDoctors()`, each with a colored top border (`doctor.color`), the name, the style (small caps) and the description. Add the explanatory line: "Each doctor reads the same evidence and the same patient, but follows a different clinical style. A blinded judge scores every plan and an adjudicator writes a consensus plan."
- **"New run" card:**
  - a checkbox list of cases (`useCases`) with a "Select all" toggle;
  - five doctor checkboxes, all checked by default;
  - toggles "Blinded judge" and "Consensus plan" (both on);
  - a cost hint: `≈ $${(0.5 * nCases).toFixed(2)} and ${2 * nCases} min with the real model`;
  - the button "Run doctor panel" → `useStartEvaluation().mutate({case_ids, doctor_ids, include_judge, include_consensus})`. Disable it when no case is selected. When all 5 doctors are checked, send `doctor_ids: null`.
- **"Previous runs" table:** Run id · Status badge (queued = slate, running = blue with a pulse, done = green, error = red) · Cases · Progress `done/total` · Created. A row click goes to `/evaluate/:runId`.

---

## F8. Run detail: the results dashboard (≈3 h)

`RunDetailPage.tsx`, using `useEvaluation(runId)`. It polls every 2 s while queued or running.

**Header:** run id, a status badge, `ProgressBar` (`done/total`), `usage.est_cost_usd` as "Cost so far $x", `usage.calls`, and `errors` (amber list) if any.

**Section 1: Leaderboard** (visible once `report` exists):
- **`Leaderboard`:** a table sorted by composite. Columns:
  - # · Doctor (`DoctorBadge`);
  - Composite: a bar inside the cell, width = composite×100%, in the doctor's color;
  - Judge (x.x / 5);
  - F1 vs reference;
  - F1 vs gold ("—" if null);
  - Citations valid (pct);
  - Diagnostic-language hits (red if > 0);
  - Avg actions;
  - Median timeframe (`fmtDays`).

  Add an info tooltip next to Composite with the formula from `contracts/README.md`.
- **`CompositeChart`:** a Recharts `BarChart` (height 220) of composite per doctor, one `Cell` per bar colored `doctor.color`, Y axis 0–1.

**Section 2: Agreement:**
- **`AgreementHeatmap`:** a 5×5 CSS grid from `report.agreement_matrix`.
  - Row and column headers are the doctor names (short).
  - Each cell shows the value (2 decimals) with background `rgba(37, 99, 235, value)` and white text when value > 0.5.
  - Caption: "Average overlap of recommended actions (Jaccard). 1.0 = identical plans."
- Show `mean_fleiss_kappa` as a big number with an interpretation label: < 0 → "worse than chance"; 0–0.2 → "slight"; 0.2–0.4 → "fair"; 0.4–0.6 → "moderate"; 0.6–0.8 → "substantial"; > 0.8 → "almost perfect".
- **`ContestedList`:** the top contested actions as rows `ACTION_LABEL · TARGET_LABEL` with an inclusion-rate bar (0–100%) and "in N cases".

**Section 3: Per-case comparison:**
- A case selector (pills, one per `CaseResult`, with a status dot).
- For the selected case:
  - **Pending or running:** `Spinner` "Doctors are writing plans…". **Error:** `ErrorBox` with `case.error`.
  - **Done:**
    - **Metrics strip:** Fleiss κ · top-priority agreement (pct) · timeframe spread (`fmtDays` or "—").
    - **`PlanColumn` grid:** `grid-cols-1 md:grid-cols-3 xl:grid-cols-6` (horizontal scroll on small screens), with columns Reference (gray header), the 5 doctors (colored headers) and Consensus (black header, if present). Each column shows:
      - its action count;
      - compact action rows: priority dot, `ACTION_LABEL · TARGET_LABEL`, `fmtDays`, citation count. Clicking a row expands it to show the description, rationale and `CitationChip`s;
      - for doctors, the judge score badge (`overall`) at the top, with the comment on hover;
      - for a `DoctorPlan` with `error`, a red box.
    - **`DisagreementTable`:** rows = `disagreements`; columns = the 5 doctors. A cell shows ✓ plus `fmtDays(timeframes[d])` if the doctor is in `included_by`, else "—". Highlight rows where the timeframes differ by > 30 days.
    - **`JudgeTable`:** rows = doctors; columns = the 5 criteria + overall; cells use a color scale (1 red → 5 green); the comment shows in an expandable row.
    - **Reference evidence:** reuse the Case Detail evidence list for `reference.evidence`.

**Done when**, in mock mode:
- `/evaluate/run_20261129_150000` first shows progress, then (after about 3 polls) the full dashboard;
- the leaderboard has 5 rows;
- the heatmap is 5×5 with 1.00 on the diagonal;
- the plan grid shows 7 columns for demo-a.

---

## F9. Switch to the real backend (checkpoints C1–C4)

1. When Dev A says B3 is done: set `VITE_USE_MOCKS=false` in `.env.development` and run `make dev` from the repo root. Home loads with real health → **C1**.
2. After B5: upload `contracts/examples/case_input_freeform.json` on the Cases page → **C2**.
3. After B7: analyze `demo-a`; citations open real PDFs at the right page → **C3**.
4. After B9: run the doctor panel on 2 cases; the dashboard fills in → **C4**.

If a real response breaks the UI but the mock didn't, the backend is violating the contract. Tell Dev A, with the endpoint and the field. **Don't** patch around it in the frontend.

---

## F10. Polish + demo readiness (≈1 h)

- **Responsive:** check at 1440 px (projector) and 390 px (phone): no horizontal page scroll except the plan grid; tables wrap or scroll inside their card.
- **Accessibility:** every button has a label; the drawer traps focus and closes on Esc; color is never the only signal (badges have text).
- **Loading and error states:** every page has all three (loading, error, empty).
- **Long-request UX:** the analyze button shows elapsed seconds while pending.
- **`frontend/README.md`:** document how to run it (`make dev` from the root), the mock mode, and how to regenerate types (`npm run gen:types`).
- **Final check:** `npm run build` passes, with zero console errors in the browser on every page in both mock and real modes.

## Demo click-path (rehearse this)

1. Home → the papers count is visible.
2. Cases → paste the data team's JSON → Upload → warnings show unknown fields being kept.
3. Patient A → Analyze → Doctor view → click a citation → the highlighted quote → Open PDF at page.
4. Toggle to Patient view.
5. Doctor Panel → select A, B, C → Run → watch the progress.
6. The run dashboard: the leaderboard, then the heatmap ("the doctors overlap only 40%"), then the per-case columns, then the consensus column.
