"""Test setup: mock LLM, temp storage, tiny fake evidence index. Runs offline and free."""
import json
import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="bloodwork-test-"))
os.environ["MOCK_LLM"] = "true"
os.environ["AUTO_IMPORT_DATA"] = "false"
os.environ["AUTO_FETCH_CORPUS"] = "false"   # tests stay offline
os.environ["STORAGE_DIR"] = str(_TMP / "storage")
os.environ["PAPERS_DIR"] = str(_TMP / "papers")          # empty: no rebuild at startup
os.environ["MANIFEST_FILE"] = str(_TMP / "manifest.json")

CHUNKS = [
    {"chunk_id": "DOC1:p2:c0", "doc_id": "DOC1", "doc_title": "HbA1c diagnosis study", "page_start": 2, "page_end": 2,
     "text": "The American Diabetes Association recommends HbA1c 6.5% or higher or fasting plasma glucose 126 mg/dL "
             "for the diagnosis of diabetes. In the absence of unequivocal hyperglycemia the result should be "
             "confirmed by repeat testing. Prediabetes is defined by HbA1c 5.7 to 6.4%."},
    {"chunk_id": "DOC2:p4:c1", "doc_id": "DOC2", "doc_title": "Kidney disease consensus", "page_start": 4, "page_end": 4,
     "text": "Screening for chronic kidney disease in people with diabetes should be performed at least annually by "
             "measuring urine albumin-to-creatinine ratio (UACR) and estimated glomerular filtration rate (eGFR). "
             "Albuminuria should be confirmed in two of three samples over 3 to 6 months."},
]
DOCS = [
    {"doc_id": "DOC1", "title": "HbA1c diagnosis study", "source": "pmc", "pmcid": "PMC1", "year": 2017,
     "journal": "J1", "pages": 10, "n_chunks": 1, "added_at": "2026-11-29T00:00:00Z"},
    {"doc_id": "DOC2", "title": "Kidney disease consensus", "source": "upload", "pmcid": None, "year": None,
     "journal": None, "pages": 14, "n_chunks": 1, "added_at": "2026-11-29T00:00:00Z"},
]
corpus = _TMP / "storage" / "corpus"
corpus.mkdir(parents=True)
(corpus / "documents.json").write_text(json.dumps(DOCS))
(corpus / "chunks.jsonl").write_text("".join(json.dumps(c) + "\n" for c in CHUNKS))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def repo():
    return REPO
