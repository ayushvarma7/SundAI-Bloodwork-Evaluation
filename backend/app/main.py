import json
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .cases.ingest import all_cases, ingest_any
from .config import settings
from .corpus import build_index, fetch
from .corpus.index import INDEX
from .evaluation.runner import load_runs
from .guideline.api import app as guideline_app
from .routers import cases, clinician, corpus, evaluations, health

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")


def bootstrap_library() -> None:
    """First start with an empty library: download the open-access evidence papers, then index them."""
    try:
        fetch.main()
        build_index.main()
        INDEX.load()
        log.info("evidence library ready: %d chunks", len(INDEX.chunks))
    except Exception as e:  # offline or blocked: the app still runs, the library stays empty
        log.warning("could not build the evidence library: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.auto_fetch_corpus and fetch.library_is_empty():
        log.info("library is empty: downloading open-access evidence papers in the background")
        threading.Thread(target=bootstrap_library, daemon=True).start()
    elif build_index.needs_rebuild():
        log.info("new PDFs in %s: building index", settings.papers_dir)
        build_index.main()
    INDEX.load()
    if not INDEX.ready:
        log.warning("evidence index is empty: put PDFs in %s and run `make corpus`", settings.papers_dir)
    if not all_cases():
        demo = json.loads((Path(__file__).parent / "demo_cases.json").read_text())
        await ingest_any(demo)
        log.info("seeded demo cases")
    if settings.auto_import_data:
        from .data.datasets import import_datasets
        await import_datasets()
    load_runs()
    log.info("ready (mock_llm=%s, provider=%s, model=%s)", settings.mock_llm, settings.provider, settings.model)
    yield


app = FastAPI(title="Bloodwork Evidence Platform", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_methods=["*"], allow_headers=["*"])
for r in (health.router, corpus.router, cases.router, evaluations.router, clinician.router):
    app.include_router(r, prefix="/api")

# Deterministic rule engine, grader and evidence watch (rules/rule_table.csv), same server:
# /api/guideline/analyze, /grade, /rules, /compare/{patient}, /evidence/{rule_id}, /evidence/check, /guidelines/ada
app.mount("/api/guideline", guideline_app)
