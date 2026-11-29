# Backend build plan (Dev A)

Execute this file **top to bottom**. Each milestone has: **Goal → Files → Code/spec → Verify → Done when**. Do not skip the Verify step. Do not start a milestone until the previous one's "Done when" is true.

## 0. Rules (read first)

1. **You edit only `backend/**`.** Never touch `frontend/`, `contracts/`, root files (`Makefile`, `.env.example`, `.gitignore`, `README.md`), or other team folders. If you think the contract must change, follow `contracts/README.md` → "Changing the contract".
2. **The contract is law.** Every response must match `contracts/openapi.yaml` exactly: same field names, every required field present (use `null`, never omit), and the same enum strings. Milestone B10 adds a test that enforces this.
3. **The only secret is `ANTHROPIC_API_KEY`**, read from the repo-root `.env`. Nothing else may require configuration. Every setting has a default in `app/config.py`.
4. **Mock mode:** if there is no API key, or `MOCK_LLM=true`, every LLM call returns deterministic fake output (B5). The whole app must run end to end in mock mode. Use it for all tests.
5. **Model:** `claude-opus-5-5` through the official `anthropic` Python SDK (1.x). Do not change the model, do not call the HTTP API by hand, and do not add other LLM providers.
6. Python 3.12 is managed by `uv`. Every command below runs from `backend/` unless it says otherwise.
7. Commit after every milestone: `git add backend && git commit -m "backend: B<n> <title>"`. Work on branch `backend/main` and open PRs into `main`.

## 1. Final file tree (what exists when you're done)

```
backend/
├── PLAN.md                    ← this file
├── README.md
├── pyproject.toml
├── .python-version            (3.12)
├── corpus/seed.json           (given: which papers to download)
├── prompts/                   (given: do not rewrite the clinical content)
│   ├── base_system.md
│   ├── reference_analyst.md
│   ├── judge.md
│   ├── consensus.md
│   ├── case_mapper.md
│   └── doctors/d1_guideline.md … d5_patient_centered.md
├── app/
│   ├── __init__.py
│   ├── main.py                FastAPI app, routers, startup
│   ├── config.py              settings (all defaults)
│   ├── models.py              pydantic models = contract schemas
│   ├── llm_schemas.py         pydantic models the LLM fills
│   ├── storage.py             JSON file store
│   ├── llm.py                 the ONLY place that calls Anthropic
│   ├── mock_llm.py            fake LLM outputs for mock mode
│   ├── demo_cases.json        3 demo patients loaded on first start
│   ├── corpus/
│   │   ├── __init__.py
│   │   ├── fetch.py           download PDFs (python -m app.corpus.fetch)
│   │   ├── pdf.py             PDF → pages → chunks
│   │   ├── index.py           BM25 index + search
│   │   └── build_index.py     (python -m app.corpus.build_index)
│   ├── cases/
│   │   ├── __init__.py
│   │   ├── aliases.py         lab/patient alias tables
│   │   └── ingest.py          any JSON → PatientCase[]
│   ├── rag/
│   │   ├── __init__.py
│   │   ├── retrieve.py        case → queries → evidence pack
│   │   ├── render.py          evidence pack + case → prompt text
│   │   ├── generate.py        run a role prompt → Plan
│   │   └── validate.py        citation + language checks
│   ├── evaluation/
│   │   ├── __init__.py
│   │   ├── doctors.py         the 5 doctors
│   │   ├── judge.py           blinded judge
│   │   ├── consensus.py       adjudicated plan
│   │   ├── metrics.py         agreement metrics + report
│   │   └── runner.py          background evaluation runs
│   └── routers/
│       ├── __init__.py
│       ├── health.py
│       ├── corpus.py
│       ├── cases.py
│       └── evaluations.py
├── storage/                   (git-ignored; created at runtime)
└── tests/
    ├── conftest.py
    ├── test_contract.py
    ├── test_ingest.py
    ├── test_validate.py
    ├── test_metrics.py
    └── test_flow_mock.py
```

Storage layout (all JSON, created on demand under `backend/storage/`):

```
storage/corpus/pdfs/<doc_id>.pdf
storage/corpus/documents.json        list[DocumentSummary]
storage/corpus/chunks.jsonl          one Chunk per line
storage/cases/<case_id>.json         PatientCase
storage/raw/<case_id>.json           the original input record
storage/analyses/<case_id>/<analysis_id>.json   Analysis
storage/runs/<run_id>.json           EvaluationRun
```

---

## B0. Project skeleton + health endpoint (≈30 min)

**Goal:** `uv run uvicorn app.main:app --port 8000` serves `GET /api/health`.

**Steps**

```bash
cd backend
echo "3.12" > .python-version
rm -f app/.gitkeep tests/.gitkeep
```

`pyproject.toml`:

```toml
[project]
name = "bloodwork-backend"
version = "1.0.0"
requires-python = ">=3.11"
dependencies = [
  "fastapi>=0.115",
  "uvicorn[standard]>=0.30",
  "anthropic>=1.0",
  "pydantic>=2.7",
  "python-dotenv>=1.0",
  "python-multipart>=0.0.9",
  "pypdf>=5.0",
  "fonttools>=4.50",
  "rank-bm25>=0.2.2",
  "rapidfuzz>=3.9",
]

[dependency-groups]
dev = ["pytest>=8", "httpx>=0.27", "jsonschema>=4.23", "pyyaml>=6", "referencing>=0.35"]

[tool.pytest.ini_options]
testpaths = ["tests"]
```

Then run `uv sync`.

`app/config.py`:

```python
import os
from pathlib import Path
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
load_dotenv(REPO_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    return default if v is None or v == "" else v.strip().lower() in {"1", "true", "yes"}


class Settings:
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "").strip()
    model: str = os.getenv("LLM_MODEL", "claude-opus-5-5")
    fallback_model: str = os.getenv("LLM_FALLBACK_MODEL", "claude-opus-4-8")
    max_concurrency: int = int(os.getenv("LLM_MAX_CONCURRENCY", "4"))
    max_tokens: int = int(os.getenv("LLM_MAX_TOKENS", "16000"))
    # Mock when explicitly asked OR when no key is present
    mock_llm: bool = _bool("MOCK_LLM", False) or not os.getenv("ANTHROPIC_API_KEY", "").strip()
    storage_dir: Path = Path(os.getenv("STORAGE_DIR", str(BACKEND_DIR / "storage")))
    prompts_dir: Path = BACKEND_DIR / "prompts"
    seed_file: Path = BACKEND_DIR / "corpus" / "seed.json"
    auto_fetch_corpus: bool = _bool("AUTO_FETCH_CORPUS", True)
    retrieval_per_query: int = 5
    evidence_max_chunks: int = 16
    evidence_max_per_doc: int = 4
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    disclaimer: str = ("Decision support only, not medical advice or a diagnosis. "
                       "Discuss every item with a licensed clinician.")
    # USD per million tokens: input, output, cache read, cache write
    prices: dict = {
        "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
        "claude-opus-4-8": (5.0, 25.0, 0.50, 6.25),
    }


settings = Settings()
```

`app/main.py` (the first version; later milestones add routers):

```python
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .config import settings
from .routers import health

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="Bloodwork Evidence Platform", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(health.router, prefix="/api")
```

`app/routers/health.py`: return `Health` with `api_key_configured=bool(settings.anthropic_api_key)`, `mock_llm=settings.mock_llm`, `model=settings.model`. In B0, return `corpus_documents=0`, `corpus_chunks=0` and `index_ready=False`. B3 makes them real.

Create empty `__init__.py` in `app/`, `app/routers/`, `app/corpus/`, `app/cases/`, `app/rag/` and `app/evaluation/`.

**Verify**

```bash
uv run uvicorn app.main:app --port 8000 &
curl -s localhost:8000/api/health
kill %1
```

**Done when** the output has all 7 keys from `contracts/examples/health.json`.

---

## B1. Contract models + storage (≈45 min)

**Goal:** pydantic models that serialize exactly to the contract, plus a tiny JSON store.

`app/models.py`: copy this exactly. It mirrors `openapi.yaml`; never add or rename fields.

```python
from __future__ import annotations
from datetime import date, datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field

ActionType = Literal["REPEAT_TEST", "ORDER_TEST", "LIFESTYLE", "MEDICATION_REVIEW",
                     "REFERRAL", "MONITOR", "URGENT_CARE", "NO_ACTION"]
Target = Literal["hba1c", "fasting_glucose", "ogtt", "lipid_panel", "uacr", "egfr_creatinine",
                 "blood_pressure", "weight_bmi", "diet", "physical_activity", "smoking",
                 "diabetes_prevention_program", "glucose_lowering_medication", "statin",
                 "bp_medication", "endocrinology", "nephrology", "primary_care_visit",
                 "eye_exam", "foot_exam", "other"]
Priority = Literal["urgent", "high", "moderate", "routine"]
FindingStatus = Literal["normal", "borderline", "abnormal", "critical", "unknown"]
PRIORITY_ORDER = {"urgent": 0, "high": 1, "moderate": 2, "routine": 3}


def now() -> datetime:
    return datetime.now(timezone.utc)


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    api_key_configured: bool
    mock_llm: bool
    model: str
    corpus_documents: int
    corpus_chunks: int
    index_ready: bool


class DocumentSummary(BaseModel):
    doc_id: str
    title: str
    source: Literal["pmc", "upload"]
    pmcid: str | None = None
    year: int | None = None
    journal: str | None = None
    pages: int
    n_chunks: int
    added_at: datetime


class Chunk(BaseModel):
    chunk_id: str
    doc_id: str
    doc_title: str
    page_start: int
    page_end: int
    text: str


class SearchRequest(BaseModel):
    query: str
    k: int = 8


class SearchHit(BaseModel):
    chunk: Chunk
    score: float


class Lab(BaseModel):
    name: str
    value: float
    unit: str | None = None
    raw_name: str


class Patient(BaseModel):
    age: float | None = None
    sex: Literal["M", "F", "unknown"] = "unknown"
    race_ethnicity: str | None = None
    bmi: float | None = None
    waist_cm: float | None = None
    sbp: float | None = None
    dbp: float | None = None
    smoker: Literal["never", "former", "current", "unknown"] = "unknown"
    has_diabetes: bool | None = None
    pregnant: bool | None = None
    medications: list[str] = Field(default_factory=list)


class ExpectedAction(BaseModel):
    action_type: ActionType
    target: Target
    timeframe_days: int | None = None


class PatientCase(BaseModel):
    case_id: str
    label: str
    source: str
    panel_date: date | None = None
    patient: Patient
    labs: list[Lab]
    notes: str | None = None
    expected_actions: list[ExpectedAction] | None = None
    extra: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=now)


class IngestResponse(BaseModel):
    cases: list[PatientCase]
    warnings: list[str]


class CaseSummary(BaseModel):
    case_id: str
    label: str
    source: str
    n_labs: int
    has_analysis: bool
    created_at: datetime


class Citation(BaseModel):
    chunk_id: str
    quote: str
    valid: bool | None = None
    doc_id: str | None = None
    doc_title: str | None = None
    page: int | None = None


class Finding(BaseModel):
    biomarker: str
    value: float | None = None
    unit: str | None = None
    status: FindingStatus
    interpretation: str
    citations: list[Citation]


class Action(BaseModel):
    rank: int
    action_type: ActionType
    target: Target
    target_detail: str | None = None
    description: str
    priority: Priority
    timeframe_days: int | None = None
    due_date: date | None = None
    rationale: str
    citations: list[Citation]

    @property
    def key(self) -> str:
        return f"{self.action_type}:{self.target}"


class Plan(BaseModel):
    summary: str
    findings: list[Finding]
    actions: list[Action]
    patient_message: str
    uncertainty_notes: str


class Validation(BaseModel):
    citation_coverage: float
    citation_validity: float
    invalid_citations: list[str]
    diagnostic_language_hits: list[str]


class Usage(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    est_cost_usd: float = 0.0

    def add(self, other: "Usage") -> "Usage":
        return Usage(**{k: getattr(self, k) + getattr(other, k) for k in Usage.model_fields})


class Analysis(BaseModel):
    analysis_id: str
    case_id: str
    created_at: datetime
    model: str
    plan: Plan
    evidence: list[Chunk]
    validation: Validation
    usage: Usage
    disclaimer: str


class Doctor(BaseModel):
    doctor_id: str
    name: str
    style: str
    description: str
    color: str


class DoctorPlan(BaseModel):
    doctor_id: str
    plan: Plan | None = None
    validation: Validation | None = None
    usage: Usage = Field(default_factory=Usage)
    error: str | None = None


class JudgeScore(BaseModel):
    doctor_id: str
    evidence_support: float
    completeness: float
    safety: float
    actionability: float
    clarity: float
    overall: float
    comment: str


class Disagreement(BaseModel):
    action_key: str
    included_by: list[str]
    excluded_by: list[str]
    timeframes: dict[str, int | None]


class CaseMetrics(BaseModel):
    pairwise_jaccard: dict[str, dict[str, float]]
    fleiss_kappa: float | None = None
    f1_vs_reference: dict[str, float]
    f1_vs_expected: dict[str, float] | None = None
    timeframe_spread_days: float | None = None
    top_priority_agreement: float


class CaseResult(BaseModel):
    case_id: str
    case_label: str
    status: Literal["pending", "running", "done", "error"] = "pending"
    reference: Analysis | None = None
    doctor_plans: list[DoctorPlan] = Field(default_factory=list)
    judge: list[JudgeScore] | None = None
    consensus: Plan | None = None
    metrics: CaseMetrics | None = None
    disagreements: list[Disagreement] = Field(default_factory=list)
    error: str | None = None


class EvaluationRequest(BaseModel):
    case_ids: list[str] | None = None
    doctor_ids: list[str] | None = None
    include_judge: bool = True
    include_consensus: bool = True


class LeaderboardRow(BaseModel):
    doctor_id: str
    name: str
    composite: float
    judge_overall: float | None = None
    f1_vs_reference: float
    f1_vs_expected: float | None = None
    citation_validity: float
    citation_coverage: float
    diagnostic_language_hits: int
    mean_actions: float
    median_timeframe_days: float | None = None


class ContestedAction(BaseModel):
    action_key: str
    n_cases: int
    mean_inclusion_rate: float


class EvaluationReport(BaseModel):
    n_cases: int
    leaderboard: list[LeaderboardRow]
    agreement_matrix: dict[str, dict[str, float]]
    mean_fleiss_kappa: float | None = None
    most_contested_actions: list[ContestedAction]


class Progress(BaseModel):
    done: int = 0
    total: int = 0


class EvaluationRunSummary(BaseModel):
    run_id: str
    status: Literal["queued", "running", "done", "error"] = "queued"
    created_at: datetime = Field(default_factory=now)
    n_cases: int
    progress: Progress


class EvaluationRun(EvaluationRunSummary):
    request: EvaluationRequest
    cases: list[CaseResult]
    report: EvaluationReport | None = None
    usage: Usage = Field(default_factory=Usage)
    errors: list[str] = Field(default_factory=list)

    def summary(self) -> EvaluationRunSummary:
        return EvaluationRunSummary(**self.model_dump(include=set(EvaluationRunSummary.model_fields)))
```

`app/storage.py` needs these functions:
- `path(*parts) -> Path`: under `settings.storage_dir`; creates parent directories.
- `write_json(p, obj)`:
  - pydantic models → `obj.model_dump(mode="json")`; lists of models → each element dumped the same way.
  - Write to `p.with_suffix(".tmp")`, then `os.replace` (an atomic write).
  - Use `json.dumps(..., indent=2, ensure_ascii=False)`.
- `read_json(p) -> Any | None`: returns `None` if the file is missing.
- `list_json(dir) -> list[Any]`: every `*.json` in the directory, sorted by file name.
- `new_id(prefix) -> str`: returns `f"{prefix}_{datetime.utcnow():%Y%m%d_%H%M%S}_{secrets.token_hex(3)}"`.

**Verify:** `uv run python -c "from app.models import *; print(Health(api_key_configured=False, mock_llm=True, model='x', corpus_documents=0, corpus_chunks=0, index_ready=False).model_dump_json())"`

**Done when** the command prints valid JSON and `uv run python -c "import app.storage"` works.

---

## B2. Corpus download (≈45 min)

**Goal:** `uv run python -m app.corpus.fetch` downloads 15–30 open-access research PDFs into `storage/corpus/pdfs/` and writes `storage/corpus/documents.json`. No API key is needed; both endpoints below were tested on 2026-11-29.

**Endpoints**
- Search: `https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=<q>&format=json&pageSize=10&resultType=lite&sort=CITED%20desc`. Each result has `pmcid`, `title`, `pubYear`, `journalTitle`.
- Metadata: `https://pmc-oa-opendata.s3.amazonaws.com/metadata/<PMCID>.<v>.json`. Try v = 1..5 and keep the **highest** version that exists (HTTP 200). The JSON has `title`, `citation`, `pdf_url` (for example `s3://pmc-oa-opendata/PMC9870667.1/PMC9870667.1.pdf?md5=…`), and `is_retracted`.
- PDF: convert `s3://pmc-oa-opendata/<path>?md5=…` to `https://pmc-oa-opendata.s3.amazonaws.com/<path>`. Drop the `?md5=…` part.
- **Do not** use `europepmc.org/articles/…?pdf=render` or `pmc.ncbi.nlm.nih.gov/.../pdf/`. Both block scripts (403 or a JavaScript challenge).

**`app/corpus/fetch.py` algorithm**

1. Load `settings.seed_file`.
2. Build the candidate list:
   - pinned PMCIDs first;
   - then, for each topic, run the search with `query = topic_query + " AND OPEN_ACCESS:y AND HAS_PDF:y"`;
   - drop results whose lowercased title contains any `exclude_title_terms`;
   - keep up to `max_per_topic` per topic;
   - deduplicate by PMCID.
3. For each candidate, stopping once `max_total_documents` succeed:
   - skip it if `storage/corpus/pdfs/<PMCID>.pdf` already exists and is already in `documents.json`;
   - fetch the metadata; skip if it's missing, if `is_retracted`, or if there's no `pdf_url`;
   - download the PDF with a 60 s timeout; skip if the bytes don't start with `%PDF`;
   - count pages with `pypdf.PdfReader`; skip if the count is outside `min_pages..max_pages`;
   - save the PDF and append a `DocumentSummary`:
     - `doc_id = pmcid`, `source="pmc"`, `pmcid=pmcid`;
     - `title` from the metadata (strip HTML tags with `re.sub(r"<[^>]+>", "", t)`);
     - `year` from the search result's `pubYear`, `journal` from its `journalTitle`;
     - `pages`; `n_chunks=0` (B3 fills it); `added_at=now()`.
   - On any exception, log a warning and continue. Never crash the whole fetch.
4. Write `documents.json`. Print `fetched N documents`.
5. Use only `urllib.request` with the header `User-Agent: bloodwork-hackathon/1.0`. Sleep 0.2 s between Europe PMC calls.
6. Add `if __name__ == "__main__": main()`.

**Verify:** `uv run python -m app.corpus.fetch && ls storage/corpus/pdfs | wc -l`

**Done when** there are ≥ 15 PDFs, `PMC9870667.pdf` exists, and re-running doesn't re-download anything.

---

## B3. PDF → chunks → BM25 index + corpus endpoints (≈1.5 h)

**Goal:** search the papers, and serve documents, chunks and PDFs.

### `app/corpus/pdf.py`

```python
import logging
import re
from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)   # silences noisy font warnings

REF_HEADING = re.compile(r"^\s*(references|bibliography|literature cited)\s*$", re.I | re.M)


def clean(text: str) -> str:
    text = text.replace("­", "")                     # soft hyphen
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)           # de-hyphenate line breaks
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n\n", text)
    return text.strip()


def extract_pages(pdf_path) -> list[str]:
    """Return cleaned text per page (index 0 = page 1). Stops at the reference list."""
    pages = []
    for i, page in enumerate(PdfReader(str(pdf_path)).pages):
        t = clean(page.extract_text() or "")
        m = REF_HEADING.search(t)
        if m and i >= 2:                                   # references heading after page 2
            pages.append(t[: m.start()].strip())
            break
        pages.append(t)
    return pages


def chunk_pages(doc_id: str, doc_title: str, pages: list[str],
                size: int = 350, overlap: int = 60) -> list[dict]:
    """Word windows within a page; pages with < 80 words are merged with the next page."""
    chunks, n = [], 0
    buf_words, buf_start = [], None
    for page_no, text in enumerate(pages, start=1):
        words = text.split()
        if buf_start is None:
            buf_start = page_no
        buf_words += words
        if len(buf_words) < 80 and page_no < len(pages):
            continue
        step = size - overlap
        for s in range(0, max(len(buf_words) - overlap, 1), step):
            piece = " ".join(buf_words[s:s + size])
            if len(piece.split()) < 30:
                continue
            chunks.append({"chunk_id": f"{doc_id}:p{buf_start}:c{n}", "doc_id": doc_id,
                           "doc_title": doc_title, "page_start": buf_start,
                           "page_end": page_no, "text": piece})
            n += 1
        buf_words, buf_start = [], None
    return chunks
```

### `app/corpus/index.py`

A module-level singleton `INDEX` with these methods:
- `load()`:
  - read `documents.json` and `chunks.jsonl`;
  - build `BM25Okapi([tokenize(c.text) for c in chunks])`;
  - set `ready = len(chunks) > 0`;
  - keep `chunks_by_id: dict[str, Chunk]` and `docs: dict[str, DocumentSummary]`.
- `search(query, k) -> list[SearchHit]`: BM25 scores, top-k with score > 0.
- `get_chunk(chunk_id) -> Chunk | None`.
- `add_document(pdf_path, summary: DocumentSummary) -> DocumentSummary`:
  - extract pages, chunk them, append to `chunks.jsonl`;
  - update `n_chunks` and `pages`;
  - rewrite `documents.json`, then call `load()`.

Tokenizer (it keeps clinical tokens like `6.5`, `hba1c` and `30mg`):

```python
import re
STOP = set("the a an of and or in on to for with by is are was were be as at from that this these those it its we our than".split())
SYN = {"a1c": "hba1c", "hemoglobin": "hba1c" , "glycated": "hba1c", "glycosylated": "hba1c",
       "fpg": "glucose", "acr": "uacr", "albuminuria": "uacr"}

def tokenize(text: str) -> list[str]:
    toks = re.findall(r"[a-z]+[0-9]*[a-z0-9]*|\d+(?:\.\d+)?", text.lower())
    return [SYN.get(t, t) for t in toks if t not in STOP]
```

### `app/corpus/build_index.py`

For every document in `documents.json` whose PDF exists:
- extract pages and chunk them;
- write all chunks to `chunks.jsonl`, rebuilding it from scratch;
- update `n_chunks` and `pages`.

Print `indexed D docs, C chunks`.

### Startup behaviour (in `main.py`)

`@app.on_event("startup")` (or a lifespan handler) does the following:
1. `INDEX.load()`.
2. If `INDEX.ready` is False **and** `settings.auto_fetch_corpus`:
   - start a background thread that runs `fetch.main()`, then `build_index.main()`, then `INDEX.load()`;
   - log `"building corpus in background…"`.
3. Seed the demo cases (B4).
4. Mark any run in `storage/runs` with status `queued` or `running` as `error`, with `errors=["interrupted by server restart"]`.

### `app/routers/corpus.py`

| Route | Behaviour |
|---|---|
| `GET /api/corpus/documents` | List of `DocumentSummary`, sorted by `year` descending (None last) |
| `POST /api/corpus/documents` | `UploadFile` + optional `title` form field. Reject non-PDF bytes with 400. `doc_id = "up_" + sha256(bytes)[:8]`. Save to `pdfs/`. Title = form title, else the PDF metadata title, else the file name. Call `INDEX.add_document`. Return 201 |
| `GET /api/corpus/documents/{doc_id}/pdf` | `FileResponse(path, media_type="application/pdf")`; 404 if missing |
| `GET /api/corpus/chunks/{chunk_id}` | The chunk, or 404 `{"detail":"chunk not found"}` |
| `POST /api/corpus/search` | `INDEX.search(req.query, req.k)` |

Update `health.py`: `corpus_documents=len(INDEX.docs)`, `corpus_chunks=len(INDEX.chunks_by_id)`, `index_ready=INDEX.ready`.

**Verify**

```bash
uv run python -m app.corpus.build_index
uv run uvicorn app.main:app --port 8000 &
curl -s -X POST localhost:8000/api/corpus/search -H 'content-type: application/json' \
  -d '{"query":"HbA1c 6.5% confirm repeat test","k":3}' | python -m json.tool | head -40
curl -s localhost:8000/api/corpus/documents | python -m json.tool | head
kill %1
```

**Done when:**
- the search returns 3 hits with relevant text;
- `index_ready` is true;
- opening `http://localhost:8000/api/corpus/documents/PMC9870667/pdf#page=4` in a browser shows the PDF at page 4.

---

## B4. Ingest ANY JSON → PatientCase (≈1.5 h)

**Goal:** `POST /api/cases` accepts whatever the data team sends.

### `app/cases/aliases.py`

Encode the two tables from `contracts/README.md` ("Canonical lab names" and "Patient field aliases") as dicts. Use **normalized** keys: lowercase, with everything except a–z and 0–9 removed (`hba1c_pct` → `hba1cpct`).

```python
def norm(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())

LAB_ALIASES: dict[str, tuple[str, str]] = {  # normalized alias -> (canonical, default unit)
    "hba1c": ("hba1c", "%"), "a1c": ("hba1c", "%"), "hemoglobina1c": ("hba1c", "%"),
    "glycohemoglobin": ("hba1c", "%"), "glycatedhemoglobin": ("hba1c", "%"),
    "hba1cpct": ("hba1c", "%"), "lbxgh": ("hba1c", "%"),
    "fastingglucose": ("fasting_glucose", "mg/dL"), "fpg": ("fasting_glucose", "mg/dL"),
    "glucosefasting": ("fasting_glucose", "mg/dL"), "glucosefastingmgdl": ("fasting_glucose", "mg/dL"),
    "fastingplasmaglucose": ("fasting_glucose", "mg/dL"), "lbxglu": ("fasting_glucose", "mg/dL"),
    # … continue for EVERY row of the contracts/README.md table …
}
PATIENT_ALIASES: dict[str, str] = {  # normalized alias -> Patient field
    "age": "age", "ageyears": "age", "ridageyr": "age",
    "sex": "sex", "gender": "sex", "riagendr": "sex",
    # … continue for every row …
}
CASE_ALIASES = {"caseid": "case_id", "id": "case_id", "patientid": "case_id", "seqn": "case_id",
                "date": "panel_date", "paneldate": "panel_date", "collectedat": "panel_date",
                "notes": "notes", "expectedactions": "expected_actions", "label": "label", "name": "label"}
LAB_CONTAINERS = {"labs", "results", "biomarkers", "tests", "panel", "labresults"}
```

### `app/cases/ingest.py`: `ingest_any(payload) -> tuple[list[PatientCase], list[str]]`

1. **Find the records**:
   - if the payload is a list, it is the records;
   - if it's a dict with a list under `cases`, `patients`, `records`, `data` or `items`, use that list;
   - otherwise use `[payload]`.

   Non-dict records → warning `"Record i skipped: not an object"`.
2. **Read lab containers first.** For each key whose norm is in `LAB_CONTAINERS`:
   - a **list of dicts**: name from the first present of `name/biomarker/test/analyte/code`; value from `value/result/val`; unit from `unit/units`;
   - a **dict**: `{name: number}` or `{name: {"value":…, "unit":…}}`.

   Each item becomes a `Lab`. Use the canonical name when the name's norm is in `LAB_ALIASES`; otherwise `name = norm-based slug` (lowercase, `_` separators). These are the only place unknown names become labs.
3. **Flatten the remaining keys** (nested dicts → `parent.child`; match on the **last** segment's norm). For each key:
   - it's in `CASE_ALIASES` → set that case field;
   - it's in `PATIENT_ALIASES` → set the patient field, applying the value mapping from the contract table. For `sbp` and `dbp`, collect all matches and average them;
   - it's in `LAB_ALIASES` and the value is numeric (or a numeric string) → `Lab(name=canonical, value=float, unit=default unit, raw_name=original key)`. If the same canonical lab appears twice, keep the first and warn;
   - anything else → `extra[original_key] = value`.
4. **Unit fixes:**
   - a glucose lab (`fasting_glucose`, `random_glucose`) whose unit mentions mmol, or whose value is < 35 → multiply by 18.016, set the unit to `mg/dL`, and warn;
   - `hba1c` with value > 20 → `% = v*0.0915+2.15` and warn.
5. **eGFR**: if there's no `egfr` lab but there is `creatinine`, plus age and sex M/F, append a computed `egfr` (raw_name `"computed:ckd-epi-2021"`):
   ```python
   k, a = (0.7, -0.241) if sex == "F" else (0.9, -0.302)
   egfr = 142 * min(scr / k, 1) ** a * max(scr / k, 1) ** -1.200 * 0.9938 ** age * (1.012 if sex == "F" else 1)
   ```
6. **Fallback mapper**:
   - if no labs were found and `not settings.mock_llm`, call the LLM (B5) with `prompts/case_mapper.md` and `llm_schemas.MappedCase`, passing the record as compact JSON (truncated to 20,000 chars);
   - use its output, and add `"Record i mapped by LLM"` to the warnings;
   - if still no labs: warning `"Record i skipped: no lab values found"`.
7. **IDs and labels:**
   - `case_id` = the given id (as a string; if it came from `seqn`, use `nhanes-<seqn>`), else `"case-" + sha1(json.dumps(record, sort_keys=True))[:8]`. If the id already exists in storage, append `-2`, `-3`, and so on;
   - `source` = `"nhanes:<seqn>"` if there's a seqn, else `"upload"`;
   - `label` = the input `label` if present, else `f"{age:g}{sex if sex!='unknown' else ''}, " + ", ".join(first two labs as "A1c 7.1")`. Abbreviations: hba1c → A1c, fasting_glucose → FPG, ldl_c → LDL. If nothing is known, use the case_id;
   - `expected_actions`: if the record has it and it validates against `ExpectedAction`, keep it; else `None` (and warn if it was present but invalid);
   - `panel_date`: parse ISO dates only; otherwise `None` plus the warning `"no panel_date; due dates use today"`.
8. Save each case to `storage/cases/<case_id>.json` and its raw record to `storage/raw/<case_id>.json`.

### `app/demo_cases.json`

Write this file exactly. On startup, if `storage/cases/` is empty, run `ingest_any(this file)`.

```json
{"cases": [
  {"case_id": "demo-a", "label": "Patient A: undiagnosed, diabetes range", "panel_date": "2026-11-29",
   "patient": {"age": 52, "sex": "M", "bmi": 31.4, "waist_cm": 108, "sbp": 132, "dbp": 83, "smoker": "former", "has_diabetes": false},
   "labs": [{"name": "hba1c", "value": 7.1, "unit": "%"}, {"name": "fasting_glucose", "value": 142, "unit": "mg/dL"},
            {"name": "triglycerides", "value": 260, "unit": "mg/dL"}, {"name": "hdl_c", "value": 36, "unit": "mg/dL"},
            {"name": "ldl_c", "value": 128, "unit": "mg/dL"}, {"name": "uacr", "value": 18, "unit": "mg/g"}]},
  {"case_id": "demo-b", "label": "Patient B: borderline, guidelines disagree", "panel_date": "2026-11-29",
   "patient": {"age": 30, "sex": "F", "race_ethnicity": "nh_asian", "bmi": 24.0, "has_diabetes": false, "notes": "family history of type 2 diabetes"},
   "labs": [{"name": "hba1c", "value": 5.9, "unit": "%"}, {"name": "fasting_glucose", "value": 98, "unit": "mg/dL"},
            {"name": "hdl_c", "value": 52, "unit": "mg/dL"}, {"name": "triglycerides", "value": 120, "unit": "mg/dL"}]},
  {"case_id": "demo-c", "label": "Patient C: known diabetes, above goal", "panel_date": "2026-11-29",
   "patient": {"age": 61, "sex": "F", "bmi": 34.2, "sbp": 138, "dbp": 84, "has_diabetes": true, "medications": ["metformin"]},
   "labs": [{"name": "hba1c", "value": 8.4, "unit": "%"}, {"name": "fasting_glucose", "value": 171, "unit": "mg/dL"},
            {"name": "uacr", "value": 45, "unit": "mg/g"}, {"name": "ldl_c", "value": 110, "unit": "mg/dL"},
            {"name": "creatinine", "value": 1.1, "unit": "mg/dL"}]}
]}
```

(Here `labs` is a list container (step 2), `patient` is flattened (step 3), and `label` is accepted from the input when present.)

### `app/routers/cases.py`

| Route | Behaviour |
|---|---|
| `GET /api/cases` | `CaseSummary` for each stored case. `has_analysis` = the analyses directory for the case is non-empty. Newest first |
| `POST /api/cases` | Body via `await request.json()` (any JSON). 400 `{"detail": "No cases could be built: <warnings>"}` if zero cases; else 201 `IngestResponse`. Invalid JSON → 400 |
| `GET /api/cases/{case_id}` | `PatientCase`, or 404 |

**Verify**

```bash
curl -s -X POST localhost:8000/api/cases -H 'content-type: application/json' \
  --data @../contracts/examples/case_input_freeform.json | python -m json.tool
curl -s -X POST localhost:8000/api/cases -H 'content-type: application/json' \
  --data @../contracts/examples/case_input_canonical.json | python -m json.tool | head -30
```

**Done when:**
- the free-form example yields 1 case with 4 labs, `has_diabetes=true`, `sex="F"`, and `extra` containing `cohort_note`;
- the canonical example yields 6 labs;
- the 3 demo cases appear in `GET /api/cases` after a fresh start (delete `storage/cases` first).

---

## B5. LLM wrapper + mock mode (≈1 h)

**Goal:** a single async function that every feature uses to get validated structured output from Claude.

### `app/llm_schemas.py`: what the model fills

These are deliberately **smaller** than the contract models; the backend adds rank, due dates and citation checks afterwards. Don't add numeric constraints (`ge=`, `le=`) here; validate after the call instead.

```python
from typing import Literal
from pydantic import BaseModel
from .models import ActionType, Target, Priority, FindingStatus


class LLMCitation(BaseModel):
    chunk_id: str
    quote: str


class LLMFinding(BaseModel):
    biomarker: str
    value: float | None
    unit: str | None
    status: FindingStatus
    interpretation: str
    citations: list[LLMCitation]


class LLMAction(BaseModel):
    action_type: ActionType
    target: Target
    target_detail: str | None
    description: str
    priority: Priority
    timeframe_days: int | None
    rationale: str
    citations: list[LLMCitation]


class LLMPlan(BaseModel):
    summary: str
    findings: list[LLMFinding]
    actions: list[LLMAction]
    patient_message: str
    uncertainty_notes: str


class LLMJudgeItem(BaseModel):
    plan_label: str
    evidence_support: int
    completeness: int
    safety: int
    actionability: int
    clarity: int
    overall: int
    comment: str


class LLMJudgeOutput(BaseModel):
    scores: list[LLMJudgeItem]


class MappedLab(BaseModel):
    name: str
    value: float
    unit: str | None
    raw_name: str


class MappedCase(BaseModel):
    age: float | None
    sex: Literal["M", "F", "unknown"]
    bmi: float | None
    sbp: float | None
    dbp: float | None
    smoker: Literal["never", "former", "current", "unknown"]
    has_diabetes: bool | None
    medications: list[str]
    labs: list[MappedLab]
    unmapped_keys: list[str]
```

### `app/llm.py`: copy this; it follows the official SDK docs

```python
import asyncio
import logging
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from .config import settings
from .models import Usage

log = logging.getLogger("llm")
T = TypeVar("T", bound=BaseModel)

_client: anthropic.AsyncAnthropic | None = None
_sem = asyncio.Semaphore(settings.max_concurrency)


class LLMError(Exception):
    pass


def _get_client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key,
                                           timeout=300.0, max_retries=4)
    return _client


def _usage(u, model: str) -> Usage:
    p_in, p_out, p_cr, p_cw = settings.prices.get(model, settings.prices[settings.model])
    cr = getattr(u, "cache_read_input_tokens", 0) or 0
    cw = getattr(u, "cache_creation_input_tokens", 0) or 0
    cost = (u.input_tokens * p_in + u.output_tokens * p_out + cr * p_cr + cw * p_cw) / 1_000_000
    return Usage(calls=1, input_tokens=u.input_tokens, output_tokens=u.output_tokens,
                 cache_read_input_tokens=cr, cache_creation_input_tokens=cw,
                 est_cost_usd=round(cost, 4))


async def call_structured(*, system: str, context: str, instruction: str,
                          schema: type[T]) -> tuple[T, Usage]:
    """system: constant text. context: evidence pack + case (cached prefix).
    instruction: role-specific text placed AFTER the cache breakpoint."""
    if settings.mock_llm:
        from .mock_llm import mock_response
        return mock_response(schema, context, instruction), Usage()

    messages = [{"role": "user", "content": [
        {"type": "text", "text": context, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": instruction},
    ]}]
    async with _sem:
        for model in (settings.model, settings.fallback_model):
            try:
                resp = await _get_client().messages.parse(
                    model=model,
                    max_tokens=settings.max_tokens,
                    system=system,
                    messages=messages,
                    output_format=schema,
                )
            except anthropic.AuthenticationError as e:
                raise LLMError("ANTHROPIC_API_KEY is invalid") from e
            except anthropic.BadRequestError as e:
                raise LLMError(f"Bad request: {e.message}") from e
            except anthropic.RateLimitError as e:
                raise LLMError("Rate limited by the API; try again shortly") from e
            except anthropic.APIStatusError as e:
                raise LLMError(f"API error {e.status_code}: {e.message}") from e
            except anthropic.APIConnectionError as e:
                raise LLMError("Network error reaching the Anthropic API") from e

            if resp.stop_reason == "refusal":
                log.warning("model %s refused; trying fallback", model)
                continue
            if resp.stop_reason == "max_tokens":
                raise LLMError("Output truncated (max_tokens reached)")
            if resp.parsed_output is None:
                raise LLMError("Model returned no structured output")
            u = _usage(resp.usage, model)
            log.info("llm %s %s in=%d out=%d cache_read=%d $%.4f", model, schema.__name__,
                     u.input_tokens, u.output_tokens, u.cache_read_input_tokens, u.est_cost_usd)
            return resp.parsed_output, u
    raise LLMError("The model declined this request")
```

Notes (don't change these):
- `thinking` is omitted on purpose. Claude Opus 5.5 then uses adaptive thinking at the default `medium` effort, which is right for these tasks.
- **Caching:** `system` plus the context block form the cached prefix. The reference analyst, the 5 doctors, the judge and the consensus for one case all send the **same** `system` and `context`, so after the first call the evidence pack is billed at about 10%. Never put timestamps or random IDs into `system` or `context`.
- Refusals are retried once on `claude-opus-4-8`.

### `app/mock_llm.py`: `mock_response(schema, context, instruction)`

The output must be deterministic and schema-valid, and it must pass citation validation.

1. Parse the chunks from the context with `re.findall(r'<chunk id="([^"]+)"[^>]*>\n(.*?)\n</chunk>', context, re.S)`. The quote = the first 12 words of a chunk's text.
2. Parse the labs from the `<patient_case>` JSON block in the context.
3. `LLMPlan`: build actions from simple, hard-coded rules:
   - hba1c ≥ 6.5 and not diabetic → `REPEAT_TEST:hba1c`, high, 14 d;
   - hba1c 5.7–6.4 → `LIFESTYLE:diabetes_prevention_program`, moderate, 30 d, plus `MONITOR:hba1c`, routine, 365 d;
   - diabetic with hba1c ≥ 7 → `MEDICATION_REVIEW:glucose_lowering_medication`, high, 90 d;
   - uacr ≥ 30 → `REPEAT_TEST:uacr`, high, 90 d;
   - triglycerides ≥ 150 → `LIFESTYLE:diet`, moderate, 90 d;
   - always → `MONITOR:egfr_creatinine`, routine, 365 d.

   Then vary the plan by doctor, detected from the instruction text: `Busy primary care` → keep the first 3; `Conservative minimalist` → keep the first 2 and double the timeframes; `Proactive` → halve the timeframes (minimum 7); `Patient-centered` → move LIFESTYLE actions first. Each action cites chunk i % n_chunks with its 12-word quote. Findings = one per lab, status `abnormal` when the lab triggered a rule, else `normal`.
4. `LLMJudgeOutput`: find the labels with `re.findall(r"### Plan ([A-Z])", instruction)`. Score = 3 + (number of actions in that plan's JSON block % 3), the same for all criteria; comment `"mock"`.
5. `MappedCase`: return an empty mapping (all None/unknown, no labs).

**Verify:** run `MOCK_LLM=true uv run python -c "..."` to call `call_structured` with a fake context containing one chunk, and print the resulting `LLMPlan`. Then do one **real** call (needs the key):

```bash
uv run python - <<'EOF'
import asyncio
from app.llm import call_structured
from app.llm_schemas import LLMPlan
ctx = '<evidence_pack>\n<chunk id="X:p1:c0" title="t" page="1">\nHbA1c of 6.5% or higher is used to diagnose diabetes and should be confirmed by repeat testing.\n</chunk>\n</evidence_pack>\n<patient_case>\n{"labs":[{"name":"hba1c","value":6.8,"unit":"%"}]}\n</patient_case>'
p, u = asyncio.run(call_structured(system=open("prompts/base_system.md").read(), context=ctx,
                   instruction=open("prompts/reference_analyst.md").read(), schema=LLMPlan))
print(p.model_dump_json(indent=2)); print(u)
EOF
```

**Done when** both print a plan; the real call shows `calls=1` and a cost.

---

## B6. Retrieval: case → evidence pack (≈1 h)

### `app/rag/retrieve.py`: `build_queries(case) -> list[str]` and `evidence_pack(case) -> list[Chunk]`

Let `L = {lab.name: lab.value}`, `dm = case.patient.has_diabetes is True`.

| Condition | Query (append the value where shown) |
|---|---|
| `hba1c` present and not dm | `f"HbA1c {v}% diagnosis diabetes prediabetes threshold 6.5 5.7 confirm repeat testing"` |
| `hba1c` present and dm | `f"HbA1c {v}% glycemic target goal type 2 diabetes monitoring every 3 months intensify treatment"` and `"individualized HbA1c goal older adults hypoglycemia"` |
| `fasting_glucose` present | `f"fasting plasma glucose {v} mg/dL impaired fasting glucose 100 126 diabetes diagnosis"` |
| hba1c 5.7–6.4 or fpg 100–125 | `"prediabetes lifestyle intervention Diabetes Prevention Program metformin prevention"` |
| `uacr` present or dm | `"urine albumin creatinine ratio albuminuria 30 mg/g confirm two of three samples chronic kidney disease diabetes annual screening"` |
| `egfr` present | `f"eGFR {v} chronic kidney disease diabetes kidney function monitoring"` |
| `ldl_c` present or dm | `"statin therapy LDL cholesterol diabetes cardiovascular risk"` |
| `triglycerides` ≥ 500 | `"severe hypertriglyceridemia pancreatitis triglycerides 500"` |
| `triglycerides` 150–499 or `hdl_c` < 40 | `"triglycerides HDL metabolic syndrome insulin resistance diabetes risk"` |
| sbp ≥ 130 or dbp ≥ 80 | `"blood pressure target 130/80 type 2 diabetes"` |
| bmi ≥ 25, or ≥ 23 if race contains `asian` | `"BMI overweight obesity screening type 2 diabetes Asian Americans lower BMI cut point weight loss"` |
| no glycemic lab abnormal and not dm | `"screening interval type 2 diabetes normal results rescreen every 3 years"` |

Then:
1. For each query, `INDEX.search(q, settings.retrieval_per_query)`.
2. Merge the hits: keep the **max** score per chunk_id, plus the query that found it.
3. Sort by score, descending, and take chunks while respecting `evidence_max_per_doc` (4) and `evidence_max_chunks` (16).
4. Make sure **every query contributes at least 1 chunk** if it had any hit: first take each query's top hit, then fill by score.
5. Return the chunks sorted by `(doc_id, page_start)` for a stable prompt; caching depends on the same input giving the same order.

If the index isn't ready, raise `LLMError("Evidence index is still building; try again in a minute")`.

### `app/rag/render.py`

```python
import json

def render_context(case, chunks) -> str:
    parts = ["<evidence_pack>"]
    for c in chunks:
        parts.append(f'<chunk id="{c.chunk_id}" title="{c.doc_title[:150]}" page="{c.page_start}">\n{c.text}\n</chunk>')
    parts.append("</evidence_pack>\n")
    payload = {
        "panel_date": str(case.panel_date) if case.panel_date else None,
        "patient": case.patient.model_dump(),
        "labs": [{"name": l.name, "value": l.value, "unit": l.unit} for l in case.labs],
        "notes": case.notes,
        "additional_fields": json.dumps(case.extra, sort_keys=True, default=str)[:2000] if case.extra else None,
    }
    parts.append("<patient_case>\n" + json.dumps(payload, sort_keys=True, indent=1) + "\n</patient_case>")
    return "\n".join(parts)
```

**Verify:** a script that loads `demo-a`, prints `build_queries`, and prints the chunk_ids and titles of the evidence pack.

**Done when** demo-a gets ≥ 8 chunks, including at least one about HbA1c diagnosis and one about kidney screening.

---

## B7. Plan generation + validation + `/analyze` (≈1.5 h)

### `app/rag/validate.py`

```python
import re
from rapidfuzz import fuzz
from ..models import Plan, Validation

DIAG = [re.compile(p, re.I) for p in [
    r"\byou (have|are diagnosed with|suffer from)\b",
    r"\bdiagnos(is|ed) of (type 2 )?(diabetes|prediabetes|ckd|kidney disease)\b",
]]


def _n(s: str) -> str:
    s = s.lower().replace("≥", ">=").replace("≤", "<=")
    s = re.sub(r"[‐-―−]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


def check_citation(cit, chunks_by_id) -> bool:
    ch = chunks_by_id.get(cit.chunk_id)
    if ch is None or not cit.quote.strip():
        return False
    q, t = _n(cit.quote), _n(ch.text)
    return q in t or fuzz.partial_ratio(q, t) >= 90


def validate_plan(plan: Plan, chunks_by_id) -> Validation:
    cits = [c for f in plan.findings for c in f.citations] + [c for a in plan.actions for c in a.citations]
    invalid = []
    for c in cits:
        ch = chunks_by_id.get(c.chunk_id)
        c.valid = check_citation(c, chunks_by_id)
        c.doc_id, c.doc_title, c.page = (ch.doc_id, ch.doc_title, ch.page_start) if ch else (None, None, None)
        if not c.valid:
            invalid.append(c.chunk_id)
    text = " ".join([plan.patient_message] + [a.description for a in plan.actions])
    hits = [m.group(0) for p in DIAG for m in p.finditer(text)]
    covered = sum(1 for a in plan.actions if a.citations)
    return Validation(
        citation_coverage=round(covered / len(plan.actions), 3) if plan.actions else 1.0,
        citation_validity=round(sum(c.valid for c in cits) / len(cits), 3) if cits else 0.0,
        invalid_citations=sorted(set(invalid)),
        diagnostic_language_hits=hits,
    )
```

### `app/rag/generate.py`

```python
async def run_role(case, chunks, role_instruction: str) -> tuple[Plan, Validation, Usage]:
    system = (settings.prompts_dir / "base_system.md").read_text()
    context = render_context(case, chunks)
    instruction = "ROLE INSTRUCTIONS:\n" + role_instruction + "\n\nWrite the follow-up plan now."
    llm_plan, usage = await call_structured(system=system, context=context,
                                            instruction=instruction, schema=LLMPlan)
    plan = to_plan(llm_plan, case)
    validation = validate_plan(plan, {c.chunk_id: c for c in chunks})
    return plan, validation, usage
```

`to_plan(llm_plan, case) -> Plan`:
1. Convert each `LLMCitation` to `Citation(chunk_id, quote)`. The validator fills the rest.
2. Ranking: sort the actions stably by `PRIORITY_ORDER[priority]`, keeping the model's order inside each priority; `rank = 1..n`.
3. `due_date = (case.panel_date or date.today()) + timedelta(days=timeframe_days)` when `timeframe_days` is not None; otherwise `None`. Clamp `timeframe_days` to 0..1825; negative values become 0.

Also add `async def analyze_case(case) -> Analysis`:
- `chunks = evidence_pack(case)`;
- `run_role(case, chunks, reference_analyst.md)`;
- build the `Analysis` (`analysis_id = new_id("an")`, `model=settings.model` or `"mock"` in mock mode, `disclaimer=settings.disclaimer`);
- save it to `storage/analyses/<case_id>/<analysis_id>.json`.

### Routes (in `routers/cases.py`)
- `POST /api/cases/{case_id}/analyze`: 404 if the case is missing; `LLMError` → `HTTPException(502, str(e))`.
- `GET /api/cases/{case_id}/analysis`: the newest file in the case's analyses directory, or 404 `{"detail":"no analysis yet"}`.

**Verify**

```bash
curl -s -X POST localhost:8000/api/cases/demo-a/analyze | python -m json.tool | head -80
```

**Done when:**
- with the real key, the plan has ≥ 3 actions, `citation_validity ≥ 0.8`, and an empty `diagnostic_language_hits`;
- with `MOCK_LLM=true`, it returns instantly with `citation_validity == 1.0`.

---

## B8. The five doctors + `/api/doctors` (≈20 min)

`app/evaluation/doctors.py`:

```python
DOCTORS = [  # MUST equal contracts/examples/doctors.json
    Doctor(doctor_id="d1_guideline", name="Guideline Purist", style="By-the-book specialist",
           description="Applies thresholds exactly as written in the evidence; cites every step; confirms before labeling.",
           color="#2563EB"),
    Doctor(doctor_id="d2_busy_pcp", name="Busy Primary Care Physician", style="Pragmatic, time-limited",
           description="15-minute visit mindset: at most three highest-yield actions.", color="#D97706"),
    Doctor(doctor_id="d3_proactive", name="Proactive Preventer", style="Early intervention",
           description="Acts on borderline values, shorter retest intervals, prevention first.", color="#DC2626"),
    Doctor(doctor_id="d4_conservative", name="Conservative Minimalist", style="Avoids over-testing",
           description="Watchful waiting, confirms before acting, longer intervals, avoids overdiagnosis.", color="#059669"),
    Doctor(doctor_id="d5_patient_centered", name="Patient-Centered Coach", style="Shared decision-making",
           description="Lifestyle first, plain language, weighs patient burden and preferences.", color="#7C3AED"),
]
DOCTOR_BY_ID = {d.doctor_id: d for d in DOCTORS}

def doctor_prompt(doctor_id: str) -> str:
    return (settings.prompts_dir / "doctors" / f"{doctor_id}.md").read_text()
```

Add `GET /api/doctors` → `DOCTORS` (in `routers/evaluations.py`).

Add the unit test `test_doctors_match_contract`: `[d.model_dump() for d in DOCTORS] == json.load(contracts/examples/doctors.json)`.

---

## B9. Evaluation: judge, consensus, metrics, runner (≈3 h)

### `app/evaluation/judge.py`: `async judge(case, chunks, doctor_plans) -> tuple[list[JudgeScore], Usage]`

1. Take only the plans that succeeded. Shuffle them with `random.Random(case.case_id)` and label them A, B, C, …
2. Instruction:

   ```
   "TASK OVERRIDE: For this request you grade plans; you do not write one.\n\n"
   + judge.md
   + "\n\n" + "\n\n".join(f"### Plan {L}\n{plan.model_dump_json(include={'summary','findings','actions','patient_message'})}")
   ```
3. `call_structured(system=base_system, context=render_context(case, chunks), instruction=..., schema=LLMJudgeOutput)`. Because it uses the same system and context, the cache is reused.
4. Map labels back to doctor_ids. Clamp the scores to 1..5. Ignore unknown labels. A missing plan gets no score.

### `app/evaluation/consensus.py`: `async consensus(case, chunks, doctor_plans) -> tuple[Plan, Validation, Usage]`

The instruction is `consensus.md` + `"\n\nPLANS TO RECONCILE:\n"` + each plan as `### <doctor name>\n<json>`. Call it through the same `run_role`-style path (the `LLMPlan` schema), then `to_plan` and `validate_plan`.

### `app/evaluation/metrics.py`

Copy these and keep the formulas; they're defined in `contracts/README.md`.

```python
import statistics
from collections import defaultdict


def keys(plan) -> set[str]:
    return {a.key for a in plan.actions} if plan else set()


def jaccard(a: set, b: set) -> float:
    return 1.0 if not (a | b) else round(len(a & b) / len(a | b), 3)


def f1(pred: set, gold: set) -> float:
    if not pred and not gold:
        return 1.0
    tp = len(pred & gold)
    if tp == 0:
        return 0.0
    p, r = tp / len(pred), tp / len(gold)
    return round(2 * p * r / (p + r), 3)


def fleiss_kappa_binary(sets: list[set]) -> float | None:
    items = sorted(set().union(*sets))
    n, N = len(sets), len(items)
    if N < 2 or n < 2:
        return None
    counts = [[sum(1 for s in sets if it in s), sum(1 for s in sets if it not in s)] for it in items]
    p_j = [sum(c[j] for c in counts) / (N * n) for j in range(2)]
    P_i = [(sum(x * x for x in c) - n) / (n * (n - 1)) for c in counts]
    P_bar, P_e = sum(P_i) / N, sum(p * p for p in p_j)
    if abs(1 - P_e) < 1e-9:
        return 1.0 if P_bar == 1 else None
    return round((P_bar - P_e) / (1 - P_e), 3)


def case_metrics(reference_plan, doctor_plans: dict, expected: set | None):
    """doctor_plans: doctor_id -> Plan (only successful ones)."""
    ids = list(doctor_plans)
    ks = {d: keys(p) for d, p in doctor_plans.items()}
    ref = keys(reference_plan)
    pj = {a: {b: jaccard(ks[a], ks[b]) for b in ids} for a in ids}
    tf = defaultdict(dict)
    for d, p in doctor_plans.items():
        for a in p.actions:
            tf[a.key][d] = a.timeframe_days
    spreads = [max(v) - min(v) for v in
               ([t for t in m.values() if t is not None] for m in tf.values()) if len(v) >= 2]
    ref_top = reference_plan.actions[0].key if reference_plan and reference_plan.actions else None
    tops = [p.actions[0].key if p.actions else None for p in doctor_plans.values()]
    disagreements = []
    for k in sorted(set().union(*ks.values()) if ks else []):
        inc = [d for d in ids if k in ks[d]]
        if 0 < len(inc) < len(ids):
            disagreements.append({"action_key": k, "included_by": inc,
                                  "excluded_by": [d for d in ids if d not in inc],
                                  "timeframes": {d: tf[k].get(d) for d in ids}})
    metrics = {
        "pairwise_jaccard": pj,
        "fleiss_kappa": fleiss_kappa_binary(list(ks.values())),
        "f1_vs_reference": {d: f1(ks[d], ref) for d in ids},
        "f1_vs_expected": {d: f1(ks[d], expected) for d in ids} if expected else None,
        "timeframe_spread_days": statistics.median(spreads) if spreads else None,
        "top_priority_agreement": round(sum(t == ref_top for t in tops) / len(tops), 3) if tops else 0.0,
    }
    return metrics, disagreements
```

`build_report(run, doctors) -> EvaluationReport`, aggregating over cases with status `done`. For each doctor:

| Field | Computation |
|---|---|
| `judge_overall` | mean of the judge `overall`; None if there are no judge scores |
| `f1_vs_reference` | mean over cases |
| `f1_vs_expected` | mean over cases that have it, else None |
| `citation_validity`, `citation_coverage` | mean of `DoctorPlan.validation` |
| `diagnostic_language_hits` | total count |
| `mean_actions` | mean of `len(plan.actions)` |
| `median_timeframe_days` | median of all non-null `timeframe_days` |
| `composite` | the formula in `contracts/README.md`, rounded to 3 decimals |

Sort the leaderboard by composite, descending.

The other report fields:
- `agreement_matrix`: element-wise mean of the per-case `pairwise_jaccard`;
- `mean_fleiss_kappa`: mean of the non-null values;
- `most_contested_actions`: for each key, the inclusion rate per case = `len(included_by)/n_doctors` (1.0 if every doctor included it, which won't appear in disagreements; compute it from the plans directly). Average over the cases where at least one doctor included it, sort by `abs(rate - 0.5)`, and keep the top 10.

### `app/evaluation/runner.py`

```python
RUNS: dict[str, EvaluationRun] = {}      # in-memory, persisted after every change
_TASKS: set[asyncio.Task] = set()        # keep references so tasks aren't garbage-collected

def start_run(req: EvaluationRequest) -> EvaluationRun:
    case_ids = req.case_ids or [c.case_id for c in all_cases()]
    unknown = [c for c in case_ids if not case_exists(c)]
    if not case_ids or unknown: raise HTTPException(400, f"Unknown or no cases: {unknown}")
    doctor_ids = req.doctor_ids or [d.doctor_id for d in DOCTORS]
    ... validate doctor_ids against DOCTOR_BY_ID (400 otherwise)
    run = EvaluationRun(run_id=new_id("run"), n_cases=len(case_ids), progress=Progress(done=0, total=len(case_ids)),
                        request=req, cases=[CaseResult(case_id=c, case_label=load_case(c).label) for c in case_ids])
    save(run); t = asyncio.create_task(_execute(run, doctor_ids)); _TASKS.add(t); t.add_done_callback(_TASKS.discard)
    return run
```

`_execute(run, doctor_ids)`:
1. `run.status = "running"`; save.
2. Process the cases **one at a time** (the LLM semaphore already parallelizes the doctors inside a case). For each `CaseResult`:
   1. `status="running"`; save.
   2. `chunks = evidence_pack(case)`.
   3. **Reference first.** It writes the prompt cache. `reference = analyze_case(case)`, set `cr.reference`, and add its usage to `run.usage`.
   4. **Doctors in parallel:** `asyncio.gather(*(run_role(case, chunks, doctor_prompt(d)) for d in doctor_ids), return_exceptions=True)`. Exception → `DoctorPlan(doctor_id=d, plan=None, validation=None, error=str(e))`.
   5. If `include_judge` and ≥ 2 doctor plans succeeded → `judge(...)`. If `include_consensus` → `consensus(...)`. Run them in parallel with `gather`. A failure of either is recorded in `run.errors` and does not fail the case.
   6. `metrics, disagreements = case_metrics(reference.plan, {d: p.plan for successful}, expected_keys or None)`.
   7. `status="done"`; `run.progress.done += 1`; save.
   8. Any exception in steps 2–3 → `cr.status="error"`, `cr.error=str(e)`; continue with the next case.
3. `run.report = build_report(run, DOCTORS)`. `status = "done"` if any case finished, else `"error"`. Save.
4. Wrap everything in `try/except Exception` → `status="error"`, append to `errors`, save. A run must never stay `running` forever.

`save(run)` writes `storage/runs/<run_id>.json` and updates `RUNS`. At startup, load all runs into `RUNS`, applying the "interrupted" fix from B3.

### `app/routers/evaluations.py`

| Route | Behaviour |
|---|---|
| `GET /api/doctors` | `DOCTORS` |
| `GET /api/evaluations` | `[r.summary() for r in RUNS.values()]`, newest first |
| `POST /api/evaluations` | `start_run(req)` → `JSONResponse(status_code=202, content=run.summary().model_dump(mode="json"))` |
| `GET /api/evaluations/{run_id}` | full `EvaluationRun`, or 404 |

Include the routers in `main.py`: `health`, `corpus`, `cases`, `evaluations`, all with `prefix="/api"`.

**Verify (mock, free):**

```bash
MOCK_LLM=true uv run uvicorn app.main:app --port 8000 &
RUN=$(curl -s -X POST localhost:8000/api/evaluations -H 'content-type: application/json' \
      -d '{"case_ids":["demo-a","demo-c"]}' | python -c "import sys,json;print(json.load(sys.stdin)['run_id'])")
sleep 3; curl -s localhost:8000/api/evaluations/$RUN | python -m json.tool | grep -E '"status"|composite' | head
kill %1
```

**Verify (real, ~$1):** the same on `demo-a` only, without `MOCK_LLM`. It takes about 2–3 minutes. Check `usage.cache_read_input_tokens > 0`; that proves caching works.

**Done when:**
- the run reaches `done`;
- the report has 5 leaderboard rows;
- the agreement matrix is 5×5 with 1.0 on the diagonal;
- in the real run, the doctors' plans visibly differ: d2 has ≤ 3 actions and d4 has the fewest.

---

## B10. Tests (≈1.5 h): all run in mock mode, free

`tests/conftest.py`:
- set `os.environ["MOCK_LLM"]="true"`, `os.environ["STORAGE_DIR"]` to a pytest `tmp_path_factory` dir and `os.environ["AUTO_FETCH_CORPUS"]="false"`, **before** importing `app`;
- build a tiny index from 2 fake chunks: write `documents.json` and `chunks.jsonl` directly into the tmp storage, then call `INDEX.load()`;
- provide a `client` fixture with `TestClient(app)`.

`tests/test_contract.py` (the most important test). Load `../contracts/openapi.yaml` and build a `referencing.Registry` exactly like `contracts/validate_examples.py`. Helper `assert_schema(data, "SchemaName", array=False)`. Then:
- `GET /api/health` → `Health`;
- `GET /api/doctors` → `Doctor[]`;
- `POST /api/cases` with each `contracts/examples/case_input_*.json` → `IngestResponse` (201);
- `GET /api/cases` → `CaseSummary[]`; `GET /api/cases/demo-a` → `PatientCase`;
- `POST /api/cases/demo-a/analyze` → `Analysis`;
- `POST /api/corpus/search` → `SearchHit[]`; `GET /api/corpus/documents` → `DocumentSummary[]`;
- `POST /api/evaluations` → 202 `EvaluationRunSummary`; then poll `GET /api/evaluations/{id}` (up to 50 × 0.1 s) until it's `done` → `EvaluationRun`, and `report` is not null;
- 404 shapes: `GET /api/cases/nope` → `Error`.

Other tests:
- `tests/test_ingest.py`: the free-form NHANES record; a list payload; `{"patients":[…]}`; mmol/L glucose conversion (7.0 → 126.1); HbA1c in mmol/mol (53 → 7.0); eGFR computed for creatinine 1.1, age 61, F (expect ≈ 57 ± 2); unknown keys land in `extra`; a payload with no labs → 400.
- `tests/test_validate.py`: an exact quote → valid; a quote with different whitespace or unicode dashes → valid; a fabricated quote → invalid; an unknown chunk_id → invalid; "You have diabetes" → 1 hit.
- `tests/test_metrics.py`:
  - Jaccard of identical sets = 1;
  - F1 examples;
  - Fleiss: 5 raters with identical sets of 3 items → 1.0;
  - items with counts [5,0],[0,5],[3,2],[2,3] (that is, 4 items rated by 5 doctors) → assert κ == 0.4 (hand-computed: P̄ = 0.7, Pₑ = 0.5);
  - `case_metrics` on 3 tiny plans gives the expected disagreements list.
- `tests/test_flow_mock.py`: ingest → analyze → evaluation run → report, end to end.

**Run:** `uv run pytest -q`. **Done when** everything passes in under 60 s with no network access.

---

## B11. Finish (≈30 min)

1. `backend/README.md`: replace it with the run instructions (from the repo root: `make setup`, `make dev`), the mock mode, the storage layout and the endpoint list (link to `contracts/openapi.yaml`).
2. Logging: one INFO line per LLM call (already in `llm.py`) and one per run state change.
3. Error hygiene: every route returns `{"detail": "..."}` on error (FastAPI's `HTTPException` does this). No stack traces in responses.
4. Final check from the repo root: `make test` passes; `make dev` → open `http://localhost:8000/docs` and every route is listed.

## Cost and speed reference

| Operation | LLM calls | Typical cost (Opus 5.5, with caching) | Time |
|---|---|---|---|
| `/analyze` one case | 1 | ~$0.05–0.10 | 20–60 s |
| Evaluation, 1 case, judge + consensus | 8 | ~$0.40–0.70 | 1.5–3 min |
| Evaluation, 10 cases | 80 | ~$4–7 | 15–25 min |

Use `MOCK_LLM=true` for all development except the explicit "real" verification steps.

## If something breaks

| Symptom | Fix |
|---|---|
| `index_ready=false` forever | Run `uv run python -m app.corpus.fetch && uv run python -m app.corpus.build_index` and read the warnings. Europe PMC may be slow; re-run it (it resumes) |
| `LLMError: ANTHROPIC_API_KEY is invalid` | Check the root `.env`; the line must be `ANTHROPIC_API_KEY=sk-ant-...` with no quotes |
| `cache_read_input_tokens` always 0 | Something in `system` or `context` varies between calls (timestamps, unsorted JSON, set ordering). `render_context` must be deterministic |
| `Output truncated` | Raise `LLM_MAX_TOKENS` to 32000 *and* switch `llm.py` to streaming (`client.messages.stream(...)` + `get_final_message()`); ask before doing this |
| Contract test fails on a missing key | A model field has no default, or you used `exclude_none`. Every contract field must serialize, even as null |
