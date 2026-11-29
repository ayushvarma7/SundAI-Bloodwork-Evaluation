import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .cases.ingest import all_cases, ingest_any
from .config import settings
from .corpus import build_index
from .corpus.index import INDEX
from .evaluation.runner import load_runs
from .routers import cases, corpus, evaluations, health

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if build_index.needs_rebuild():
        log.info("new PDFs in %s: building index", settings.papers_dir)
        build_index.main()
    INDEX.load()
    if not INDEX.ready:
        log.warning("evidence index is empty: put PDFs in %s and run `make corpus`", settings.papers_dir)
    if not all_cases():
        demo = json.loads((Path(__file__).parent / "demo_cases.json").read_text())
        await ingest_any(demo)
        log.info("seeded demo cases")
    load_runs()
    log.info("ready (mock_llm=%s, model=%s)", settings.mock_llm, settings.model)
    yield


app = FastAPI(title="Bloodwork Evidence Platform", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_methods=["*"], allow_headers=["*"])
for r in (health.router, corpus.router, cases.router, evaluations.router):
    app.include_router(r, prefix="/api")
