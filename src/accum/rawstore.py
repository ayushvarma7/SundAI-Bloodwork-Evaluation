"""Immutable, content-addressed raw document store (Phase 2).

There is deliberately no update or delete function. SQLite triggers block UPDATE/DELETE on the
metadata table, so even direct SQL cannot rewrite history.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Iterable

from accum.ids import doc_id_for, normalize_text_bytes
from accum.models import RawDocument, TimePrecision, now_utc, utc

_SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_documents (
    doc_id TEXT PRIMARY KEY,
    patient_id TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    authored_at TEXT,
    authored_precision TEXT NOT NULL,
    received_at TEXT NOT NULL,
    source TEXT NOT NULL,
    synthetic INTEGER NOT NULL CHECK (synthetic IN (0, 1)),
    licence TEXT NOT NULL CHECK (length(trim(licence)) > 0),
    reply_to TEXT,
    content_path TEXT NOT NULL,
    is_text INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS raw_by_patient ON raw_documents(patient_id, authored_at);
CREATE TRIGGER IF NOT EXISTS raw_no_update BEFORE UPDATE ON raw_documents
BEGIN SELECT RAISE(ABORT, 'raw documents are immutable'); END;
CREATE TRIGGER IF NOT EXISTS raw_no_delete BEFORE DELETE ON raw_documents
BEGIN SELECT RAISE(ABORT, 'raw documents are immutable'); END;
CREATE VIRTUAL TABLE IF NOT EXISTS raw_fts USING fts5(
    doc_id UNINDEXED, patient_id UNINDEXED, body, tokenize = 'porter unicode61'
);
CREATE TABLE IF NOT EXISTS raw_embeddings (
    doc_id TEXT NOT NULL, model TEXT NOT NULL, vector BLOB NOT NULL, PRIMARY KEY (doc_id, model)
);
"""

_COLS = (
    "doc_id, patient_id, doc_type, authored_at, authored_precision, received_at, source, synthetic, "
    "licence, reply_to, content_path"
)


class RawStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        (self.root / "raw").mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "raw.sqlite", check_same_thread=False)
        self.db.executescript(_SCHEMA)

    # ------------------------------------------------------------------ write (insert only)

    def put(
        self,
        content: bytes | str,
        *,
        patient_id: str,
        doc_type: str,
        authored_at: datetime | None,
        authored_precision: TimePrecision | str,
        source: str,
        synthetic: bool,
        licence: str,
        received_at: datetime | None = None,
        reply_to: str | None = None,
    ) -> tuple[RawDocument, bool]:
        """Store a document. Returns (document, created). Same bytes -> same doc_id, one row."""
        if synthetic is None or not isinstance(synthetic, bool):
            raise ValueError("synthetic is required and must be a bool")
        if not licence or not str(licence).strip():
            raise ValueError("licence is required")
        authored_at = utc(authored_at)
        doc_id = doc_id_for(patient_id, doc_type, authored_at, content)
        existing = self.get(doc_id)
        if existing is not None:
            return existing, False
        normalized = normalize_text_bytes(content)
        try:
            text = normalized.decode("utf-8")
            is_text = True
        except UnicodeDecodeError:
            text, is_text = None, False
        rel = Path("raw") / doc_id[4:6] / f"{doc_id}.{'txt' if is_text else 'bin'}"
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(normalized if is_text else (content if isinstance(content, bytes) else normalized))
        doc = RawDocument(
            doc_id=doc_id,
            patient_id=patient_id,
            doc_type=doc_type,
            authored_at=authored_at,
            authored_precision=TimePrecision(authored_precision),
            received_at=utc(received_at) or now_utc(),
            source=source,
            synthetic=synthetic,
            licence=licence,
            reply_to=reply_to,
            content_path=str(rel),
        )
        with self.db:
            self.db.execute(
                f"INSERT INTO raw_documents ({_COLS}, is_text) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    doc.doc_id, doc.patient_id, doc.doc_type,
                    doc.authored_at.isoformat() if doc.authored_at else None,
                    doc.authored_precision.value, doc.received_at.isoformat(), doc.source,
                    int(doc.synthetic), doc.licence, doc.reply_to, doc.content_path, int(is_text),
                ),
            )
            if is_text:
                self.db.execute(
                    "INSERT INTO raw_fts (doc_id, patient_id, body) VALUES (?,?,?)", (doc_id, patient_id, text)
                )
        return doc, True

    # ------------------------------------------------------------------ read

    @staticmethod
    def _row(r) -> RawDocument:
        return RawDocument(
            doc_id=r[0], patient_id=r[1], doc_type=r[2], authored_at=r[3], authored_precision=r[4],
            received_at=r[5], source=r[6], synthetic=bool(r[7]), licence=r[8], reply_to=r[9], content_path=r[10],
        )

    def get(self, doc_id: str) -> RawDocument | None:
        r = self.db.execute(f"SELECT {_COLS} FROM raw_documents WHERE doc_id = ?", (doc_id,)).fetchone()
        return self._row(r) if r else None

    def text(self, doc_id: str) -> str:
        doc = self.get(doc_id)
        if doc is None:
            raise KeyError(doc_id)
        return (self.root / doc.content_path).read_text(encoding="utf-8")

    def list(self, patient_id: str | None = None, doc_type: str | None = None) -> list[RawDocument]:
        q = f"SELECT {_COLS} FROM raw_documents WHERE 1=1"
        args: list = []
        if patient_id:
            q += " AND patient_id = ?"
            args.append(patient_id)
        if doc_type:
            q += " AND doc_type = ?"
            args.append(doc_type)
        q += " ORDER BY patient_id, authored_at, doc_id"
        return [self._row(r) for r in self.db.execute(q, args)]

    def patients(self, prefix: str | None = None) -> list[str]:
        q = "SELECT DISTINCT patient_id FROM raw_documents"
        args: list = []
        if prefix:
            q += " WHERE patient_id LIKE ?"
            args.append(prefix + "%")
        return [r[0] for r in self.db.execute(q + " ORDER BY patient_id", args)]

    def count(self, patient_id: str | None = None) -> int:
        if patient_id:
            return self.db.execute("SELECT count(*) FROM raw_documents WHERE patient_id = ?", (patient_id,)).fetchone()[0]
        return self.db.execute("SELECT count(*) FROM raw_documents").fetchone()[0]

    @staticmethod
    def _fts_query(terms: str | Iterable[str]) -> str:
        if isinstance(terms, str):
            terms = [terms]
        phrases = []
        for t in terms:
            words = re.findall(r"[\w]+", t.lower())
            if words:
                phrases.append('"' + " ".join(words) + '"')
        return " OR ".join(phrases)

    def search(
        self, query: str | Iterable[str], patient_id: str | None = None, limit: int = 100
    ) -> list[RawDocument]:
        """Full-text search. A string is one phrase; a list is OR-ed phrases (names + aliases)."""
        fts = self._fts_query(query)
        if not fts:
            return []
        q = "SELECT doc_id FROM raw_fts WHERE raw_fts MATCH ?"
        args: list = [fts]
        if patient_id:
            q += " AND patient_id = ?"
            args.append(patient_id)
        q += " ORDER BY rank LIMIT ?"
        args.append(limit)
        ids = [r[0] for r in self.db.execute(q, args)]
        return [d for d in (self.get(i) for i in ids) if d is not None]

    # ------------------------------------------------------------------ derived cache (not part of the record)

    def embedding(self, doc_id: str, model: str) -> list[float] | None:
        import numpy as np

        r = self.db.execute("SELECT vector FROM raw_embeddings WHERE doc_id=? AND model=?", (doc_id, model)).fetchone()
        return np.frombuffer(r[0], dtype=np.float32).tolist() if r else None

    def put_embedding(self, doc_id: str, model: str, vector: list[float]) -> None:
        import numpy as np

        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO raw_embeddings (doc_id, model, vector) VALUES (?,?,?)",
                (doc_id, model, np.asarray(vector, dtype=np.float32).tobytes()),
            )

    def close(self) -> None:
        self.db.close()
