"""Wires the stores together for one workspace (SQLite side stores) and one graph namespace."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from accum import config
from accum.embeddings import get_embedder
from accum.events import Outbox
from accum.factstore.base import FactStore, InMemoryFactStore
from accum.firewall import EvalStore, Firewall, Mask
from accum.llm_cache import CachedLLM
from accum.rawstore import RawStore
from accum.reconcile import Reconciler
from accum.registry.ops import Registry
from accum.views import Views


@dataclass
class Context:
    workspace: Path
    namespace: str
    rawstore: RawStore
    registry: Registry
    factstore: FactStore
    outbox: Outbox
    reconciler: Reconciler
    views: Views
    evalstore: EvalStore
    firewall: Firewall
    embedder: Any
    llm: CachedLLM
    jobs: sqlite3.Connection
    extras: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(cls, workspace: str | Path | None = None, namespace: str | None = None, factstore: str = "graphiti",
               mask: Mask | None = None, llm: CachedLLM | None = None) -> "Context":
        ws = Path(workspace) if workspace else config.resolve_path(config.get("paths.workspace", "var/workspace"))
        ws.mkdir(parents=True, exist_ok=True)
        ns = namespace or config.get("falkordb.graph", "accum")
        embedder = get_embedder()
        outbox = Outbox(ws / "events.sqlite")
        registry = Registry(ws / "registry.sqlite", embedder, seed=False)
        if factstore == "memory":
            fs: FactStore = InMemoryFactStore(ns)
        else:
            from accum.factstore.graphiti_store import GraphitiFactStore

            fs = GraphitiFactStore(ns, config.get("falkordb.host"), int(config.get("falkordb.port")))
        evalstore = EvalStore(ws / "eval.sqlite")
        jobs = sqlite3.connect(ws / "jobs.sqlite", check_same_thread=False)
        jobs.executescript(
            """
            CREATE TABLE IF NOT EXISTS processed (
                doc_id TEXT NOT NULL, extractor TEXT NOT NULL, run_id TEXT NOT NULL, at TEXT NOT NULL,
                PRIMARY KEY (doc_id, extractor)
            );
            CREATE TABLE IF NOT EXISTS backfill_jobs (
                job_id INTEGER PRIMARY KEY AUTOINCREMENT, concept_id TEXT NOT NULL, version INTEGER NOT NULL,
                patient_scope TEXT, status TEXT NOT NULL, created_at TEXT NOT NULL, finished_at TEXT,
                run_id TEXT, candidates INTEGER, processed INTEGER, facts_written INTEGER, incomplete INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS backfill_coverage (
                patient_id TEXT NOT NULL, concept_id TEXT NOT NULL, status TEXT NOT NULL, job_id INTEGER,
                checked_at TEXT NOT NULL, PRIMARY KEY (patient_id, concept_id)
            );
            """
        )
        ctx = cls(
            workspace=ws, namespace=ns, rawstore=RawStore(ws), registry=registry, factstore=fs, outbox=outbox,
            reconciler=Reconciler(fs, outbox, ws / "reconcile.sqlite"), views=Views(fs, registry),
            evalstore=evalstore, firewall=Firewall(evalstore, mask), embedder=embedder, llm=llm or CachedLLM(),
            jobs=jobs,
        )
        registry.listeners.append(ctx._on_registry_event)
        if registry.version == 0:
            registry.load_seed()
        return ctx

    # ------------------------------------------------------------------ registry -> outbox / backfill queue

    def _on_registry_event(self, event: str, payload: dict[str, Any]) -> None:
        if event == "schema_changed":
            self.outbox.emit("schema_changed", payload=payload)
        elif event == "review_requested":
            self.outbox.emit("review_requested", payload=payload)
        elif event == "concept_activated":
            from accum.models import now_utc

            with self.jobs:
                self.jobs.execute(
                    "INSERT INTO backfill_jobs (concept_id, version, status, created_at) VALUES (?,?,?,?)",
                    (payload["concept_id"], payload["version"], "queued", now_utc().isoformat()),
                )

    def set_mask(self, mask: Mask | None) -> None:
        self.firewall.mask = mask

    def close(self) -> None:
        self.rawstore.close()
        self.factstore.close()
