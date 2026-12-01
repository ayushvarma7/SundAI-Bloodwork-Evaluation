"""Versioned concept storage. Concept versions and the operation log are insert-only."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from accum.models import FactKind, LabelRole, now_utc, utc
from accum.registry.shapes import declared_schema, parse_field

ConceptStatus = Literal["proposed", "provisional", "active", "deprecated"]
ONTOLOGY_SYSTEMS = ("snomed", "loinc", "rxnorm", "icd10", "hpo")


def normalize_name(s: str) -> str:
    s = s.lower().replace("_", " ").replace("-", " ")
    s = re.sub(r"[^\w\s()/%]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def slug(s: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", s.lower())).strip("_") or "concept"


class Concept(BaseModel):
    concept_id: str
    version: int = 1
    status: ConceptStatus = "active"
    name: str
    aliases: list[str] = Field(default_factory=list)
    kind: FactKind
    label_role: LabelRole = LabelRole.INPUT
    value_type: dict[str, Any]
    canonical_unit: str | None = None
    description: str
    ontology: dict[str, str | None] = Field(default_factory=dict)
    scale: dict[str, Any] | None = None
    created_by: str = "seed"
    reason: str | None = None
    same_as: list[str] = Field(default_factory=list)
    supersedes: str | None = None
    created_at: datetime = Field(default_factory=now_utc)

    @field_validator("created_at", mode="before")
    @classmethod
    def _utc(cls, v):
        return utc(v)

    @field_validator("ontology", mode="before")
    @classmethod
    def _onto(cls, v):
        v = dict(v or {})
        return {k: (str(v[k]) if v.get(k) is not None else None) for k in ONTOLOGY_SYSTEMS}

    @field_validator("value_type")
    @classmethod
    def _vt(cls, v):
        for spec in v.values():
            parse_field(spec)
        return v

    def all_names(self) -> list[str]:
        return [self.name, *self.aliases]

    def json_schema(self) -> dict[str, Any]:
        return declared_schema(self.value_type)

    @property
    def is_live(self) -> bool:
        return self.status in ("active", "provisional")


class FieldProposal(BaseModel):
    """A request for a new concept, from the extractor (bottom-up) or Part 2 (top-down)."""

    name: str
    description: str
    kind: FactKind
    value_type: dict[str, Any] = Field(default_factory=lambda: {"status": ["present", "absent", "unknown"]})
    canonical_unit: str | None = None
    aliases: list[str] = Field(default_factory=list)
    ontology: dict[str, str | None] = Field(default_factory=dict)
    label_role: LabelRole = LabelRole.INPUT
    scale: dict[str, Any] | None = None
    concept_id: str | None = None
    evidence: dict[str, Any] | None = None  # {"doc_id":..., "span": [a, b], "text": ...}


class RegistryResult(BaseModel):
    status: Literal["active", "provisional", "review", "rejected", "deprecated"]
    concept_id: str | None = None
    version: int | None = None
    reason: str | None = None
    pointer: str | None = None  # existing concept for duplicates
    review_id: int | None = None
    similarity: float | None = None
    # Part 2 change R3: filled by request_fields(..., wait_seconds=N)
    new_fact_ids: list[str] = Field(default_factory=list)
    backfill_status: str | None = None  # done | incomplete | timeout | not_run


_SCHEMA = """
CREATE TABLE IF NOT EXISTS concept_versions (
    concept_id TEXT NOT NULL, version INTEGER NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL,
    op_id INTEGER NOT NULL, PRIMARY KEY (concept_id, version)
);
CREATE TRIGGER IF NOT EXISTS cv_no_update BEFORE UPDATE ON concept_versions
BEGIN SELECT RAISE(ABORT, 'concept versions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS cv_no_delete BEFORE DELETE ON concept_versions
BEGIN SELECT RAISE(ABORT, 'concept versions are immutable'); END;
CREATE TABLE IF NOT EXISTS registry_ops (
    op_id INTEGER PRIMARY KEY AUTOINCREMENT, op TEXT NOT NULL, concept_id TEXT, version INTEGER,
    payload TEXT NOT NULL, created_by TEXT NOT NULL, reason TEXT, at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS ops_no_update BEFORE UPDATE ON registry_ops
BEGIN SELECT RAISE(ABORT, 'registry log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS ops_no_delete BEFORE DELETE ON registry_ops
BEGIN SELECT RAISE(ABORT, 'registry log is append-only'); END;
CREATE TABLE IF NOT EXISTS review_queue (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT, op TEXT NOT NULL, payload TEXT NOT NULL,
    reason TEXT NOT NULL, pointer TEXT, similarity REAL, requested_by TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL, resolved_at TEXT, resolved_by TEXT,
    resolution TEXT
);
CREATE TABLE IF NOT EXISTS concept_embeddings (
    concept_id TEXT NOT NULL, version INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
    vector TEXT NOT NULL, PRIMARY KEY (concept_id, version, kind, text)
);
"""


class RegistryStore:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(_SCHEMA)

    # -- versions
    def insert_version(self, concept: Concept, op_id: int) -> None:
        self.db.execute(
            "INSERT INTO concept_versions (concept_id, version, status, body, op_id) VALUES (?,?,?,?,?)",
            (concept.concept_id, concept.version, concept.status, concept.model_dump_json(), op_id),
        )

    def get(self, concept_id: str, version: int | None = None) -> Concept | None:
        if version is None:
            r = self.db.execute(
                "SELECT body FROM concept_versions WHERE concept_id=? ORDER BY version DESC LIMIT 1", (concept_id,)
            ).fetchone()
        else:
            r = self.db.execute(
                "SELECT body FROM concept_versions WHERE concept_id=? AND version=?", (concept_id, version)
            ).fetchone()
        return Concept.model_validate_json(r[0]) if r else None

    def latest_all(self) -> list[Concept]:
        rows = self.db.execute(
            "SELECT body FROM concept_versions cv WHERE version = "
            "(SELECT max(version) FROM concept_versions WHERE concept_id = cv.concept_id) ORDER BY concept_id"
        ).fetchall()
        return [Concept.model_validate_json(r[0]) for r in rows]

    def history(self, concept_id: str) -> list[Concept]:
        rows = self.db.execute(
            "SELECT body FROM concept_versions WHERE concept_id=? ORDER BY version", (concept_id,)
        ).fetchall()
        return [Concept.model_validate_json(r[0]) for r in rows]

    # -- op log
    def log_op(self, op: str, concept_id: str | None, version: int | None, payload: dict, created_by: str,
               reason: str | None) -> int:
        cur = self.db.execute(
            "INSERT INTO registry_ops (op, concept_id, version, payload, created_by, reason, at) VALUES (?,?,?,?,?,?,?)",
            (op, concept_id, version, json.dumps(payload, default=str), created_by, reason, now_utc().isoformat()),
        )
        return int(cur.lastrowid)

    def ops(self) -> list[dict]:
        cols = ["op_id", "op", "concept_id", "version", "payload", "created_by", "reason", "at"]
        return [dict(zip(cols, r)) for r in self.db.execute(f"SELECT {', '.join(cols)} FROM registry_ops ORDER BY op_id")]

    def registry_version(self) -> int:
        return int(self.db.execute("SELECT coalesce(max(op_id), 0) FROM registry_ops").fetchone()[0])

    # -- review queue (mutable workflow state, not schema history)
    def enqueue_review(self, op: str, payload: dict, reason: str, requested_by: str, pointer: str | None = None,
                       similarity: float | None = None) -> int:
        cur = self.db.execute(
            "INSERT INTO review_queue (op, payload, reason, pointer, similarity, requested_by, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (op, json.dumps(payload, default=str), reason, pointer, similarity, requested_by, now_utc().isoformat()),
        )
        return int(cur.lastrowid)

    def reviews(self, status: str | None = "open") -> list[dict]:
        cols = ["review_id", "op", "payload", "reason", "pointer", "similarity", "requested_by", "status",
                "created_at", "resolved_at", "resolved_by", "resolution"]
        q = f"SELECT {', '.join(cols)} FROM review_queue"
        args: tuple = ()
        if status:
            q += " WHERE status = ?"
            args = (status,)
        rows = [dict(zip(cols, r)) for r in self.db.execute(q + " ORDER BY review_id", args)]
        for r in rows:
            r["payload"] = json.loads(r["payload"])
        return rows

    def resolve_review(self, review_id: int, status: str, by: str, resolution: str) -> None:
        self.db.execute(
            "UPDATE review_queue SET status=?, resolved_at=?, resolved_by=?, resolution=? WHERE review_id=?",
            (status, now_utc().isoformat(), by, resolution, review_id),
        )

    # -- embedding cache
    def cached_vector(self, concept_id: str, version: int, kind: str, text: str) -> list[float] | None:
        r = self.db.execute(
            "SELECT vector FROM concept_embeddings WHERE concept_id=? AND version=? AND kind=? AND text=?",
            (concept_id, version, kind, text),
        ).fetchone()
        return json.loads(r[0]) if r else None

    def cache_vector(self, concept_id: str, version: int, kind: str, text: str, vector: list[float]) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO concept_embeddings (concept_id, version, kind, text, vector) VALUES (?,?,?,?,?)",
            (concept_id, version, kind, text, json.dumps([round(x, 6) for x in vector])),
        )
