"""In-memory BM25 index over chunks.jsonl, plus document registry."""
import json
import logging
import re
import threading

from rank_bm25 import BM25Plus

from .. import storage
from ..models import Chunk, DocumentSummary, SearchHit

log = logging.getLogger("index")

STOP = set("the a an of and or in on to for with by is are was were be as at from that this "
           "these those it its we our than".split())
SYN = {"a1c": "hba1c", "hemoglobin": "hba1c", "glycated": "hba1c", "glycosylated": "hba1c",
       "fpg": "glucose", "acr": "uacr", "albuminuria": "uacr"}


def tokenize(text: str) -> list[str]:
    toks = re.findall(r"[a-z]+[0-9]*[a-z0-9]*|\d+(?:\.\d+)?", text.lower())
    return [SYN.get(t, t) for t in toks if t not in STOP]


def documents_path():
    return storage.path("corpus", "documents.json")


def chunks_path():
    return storage.path("corpus", "chunks.jsonl")


def pdf_path(doc_id: str):
    return storage.path("corpus", "pdfs", f"{doc_id}.pdf")


class Index:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.docs: dict[str, DocumentSummary] = {}
        self.chunks: list[Chunk] = []
        self.chunks_by_id: dict[str, Chunk] = {}
        self._bm25: BM25Plus | None = None
        self._token_sets: list[set[str]] = []

    @property
    def ready(self) -> bool:
        return self._bm25 is not None and bool(self.chunks)

    def load(self) -> None:
        docs = [DocumentSummary(**d) for d in (storage.read_json(documents_path()) or [])]
        chunks: list[Chunk] = []
        cp = chunks_path()
        if cp.exists():
            with cp.open() as f:
                chunks = [Chunk(**json.loads(line)) for line in f if line.strip()]
        tokens = [tokenize(c.text) for c in chunks]
        bm25 = BM25Plus(tokens) if chunks else None
        with self._lock:
            self.docs = {d.doc_id: d for d in docs}
            self.chunks = chunks
            self.chunks_by_id = {c.chunk_id: c for c in chunks}
            self._bm25 = bm25
            self._token_sets = [set(t) for t in tokens]
        log.info("index loaded: %d docs, %d chunks", len(self.docs), len(self.chunks))

    def search(self, query: str, k: int = 8, doc_ids: set[str] | None = None) -> list[SearchHit]:
        with self._lock:
            if not self.ready:
                return []
            q = tokenize(query)
            scores = self._bm25.get_scores(q)
            chunks, token_sets = self.chunks, self._token_sets
        qset = set(q)
        # BM25Plus gives every chunk a baseline score; keep only chunks sharing a query term
        matching = [i for i in range(len(chunks)) if token_sets[i] & qset
                    and (doc_ids is None or chunks[i].doc_id in doc_ids)]
        top = sorted(matching, key=lambda i: scores[i], reverse=True)[:k]
        return [SearchHit(chunk=chunks[i], score=round(float(scores[i]), 4)) for i in top]

    def get_chunk(self, chunk_id: str) -> Chunk | None:
        return self.chunks_by_id.get(chunk_id)

    def add_document(self, summary: DocumentSummary, chunks: list[Chunk]) -> DocumentSummary:
        """Append one already-chunked document (used by PDF upload)."""
        docs = [d for d in (storage.read_json(documents_path()) or []) if d["doc_id"] != summary.doc_id]
        docs.append(summary.model_dump(mode="json"))
        storage.write_json(documents_path(), docs)
        existing = []
        cp = chunks_path()
        if cp.exists():
            existing = [line for line in cp.read_text().splitlines()
                        if line.strip() and json.loads(line)["doc_id"] != summary.doc_id]
        cp.write_text("\n".join(existing + [c.model_dump_json() for c in chunks]) + "\n")
        self.load()
        return summary


INDEX = Index()
