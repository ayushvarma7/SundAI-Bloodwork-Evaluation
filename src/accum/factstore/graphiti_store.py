"""Fact store on FalkorDB using Graphiti's graph schema (ADR-001).

Layout (compatible with graphiti_core so its edge search works over our facts):
  * one FalkorDB graph per patient group: graph name == group_id == f"{namespace}__{patient_id}"
    (Graphiti on FalkorDB routes each group_id to its own graph; Phase 0, S4)
  * (:Entity:Patient {uuid, name=patient_id}) -[:RELATES_TO]-> (:Entity:Concept {uuid, name=concept_id})
  * one RELATES_TO edge per fact *version*, with Graphiti's temporal fields:
        valid_at = valid_from, invalid_at = valid_to, created_at = recorded_at, expired_at = superseded_at
    plus flat attributes for filtering and `fact_json` (FalkorDB rejects nested maps as properties; S3).

Writes are direct Cypher (no LLM): Graphiti's add_triplet/add_episode run LLM-driven dedupe and
invalidation, which Phase 7 says must not decide our temporal semantics.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from accum.factstore.base import FactStore
from accum.ids import edge_uuid, node_uuid
from accum.models import INTERVAL_KINDS, Fact, now_utc

_BATCH = 500


def graph_invalid_at(f: Fact) -> str | None:
    """Graphiti's invalid_at means "stopped being true", so only state intervals set it. A point fact's
    uncertainty window end is kept as window_end (and in fact_json), never as invalid_at."""
    return f.valid_to.isoformat() if (f.kind in INTERVAL_KINDS and f.valid_to) else None


def fact_text(f: Fact) -> str:
    who = f"{f.relation} (family)" if f.subject == "family_member" else "patient"
    val = ""
    if isinstance(f.value, dict):
        val = ", ".join(f"{k}={v}" for k, v in f.value.items() if v not in (None, ""))
    elif f.value is not None:
        val = f"{f.value:g}" if isinstance(f.value, float) else str(f.value)
    unit = f" {f.unit}" if f.unit else ""
    return f"{who}: {f.concept_id.removeprefix('c.')} {val}{unit} [{f.assertion}]".replace("  ", " ").strip()


class GraphitiFactStore(FactStore):
    def __init__(self, namespace: str, host: str, port: int):
        from falkordb import FalkorDB

        self.namespace = namespace
        self.db = FalkorDB(host=host, port=port)
        self._indexed: set[str] = set()

    # ------------------------------------------------------------------ naming

    def group_id(self, patient_id: str) -> str:
        return f"{self.namespace}__{patient_id}"

    def _graph(self, patient_id: str):
        return self.db.select_graph(self.group_id(patient_id))

    def _ensure_indices(self, patient_id: str) -> None:
        gid = self.group_id(patient_id)
        if gid in self._indexed:
            return
        from graphiti_core.driver.driver import GraphProvider
        from graphiti_core.graph_queries import get_fulltext_indices, get_range_indices

        g = self._graph(patient_id)
        # Graphiti's own index set (range first, then fulltext, as its Falkor driver does) + ours.
        queries = [*get_range_indices(GraphProvider.FALKORDB), *get_fulltext_indices(GraphProvider.FALKORDB),
                   "CREATE INDEX FOR ()-[e:RELATES_TO]-() ON (e.fact_id)"]
        for q in queries:
            try:
                g.query(q)
            except Exception as ex:  # index exists
                msg = str(ex).lower()
                if not any(w in msg for w in ("already indexed", "already exists", "stopwords are already set")):
                    raise
        self._indexed.add(gid)

    # ------------------------------------------------------------------ write

    def write_versions(self, facts: list[Fact], embeddings: dict[str, list[float]] | None = None) -> None:
        by_patient: dict[str, list[Fact]] = {}
        for f in facts:
            by_patient.setdefault(f.patient_id, []).append(f)
        for pid, pf in by_patient.items():
            self._ensure_indices(pid)
            g = self._graph(pid)
            gid = self.group_id(pid)
            now = now_utc().isoformat()
            g.query(
                "MERGE (p:Entity:Patient {uuid: $u}) ON CREATE SET p.name = $name, p.group_id = $g, "
                "p.created_at = $now, p.summary = '', p.labels = ['Patient']",
                {"u": node_uuid(gid, "patient:" + pid), "name": pid, "g": gid, "now": now},
            )
            rows = []
            for f in pf:
                rows.append({
                    "c_uuid": node_uuid(gid, "concept:" + f.concept_id),
                    "concept_id": f.concept_id,
                    "uuid": edge_uuid(f.fact_id, f.version),
                    "emb": (embeddings or {}).get(f.fact_id),
                    "props": self._props(f, gid),
                })
            for i in range(0, len(rows), _BATCH):
                chunk = rows[i : i + _BATCH]
                g.query(
                    "MATCH (p:Patient {uuid: $pu}) "
                    "UNWIND $rows AS r "
                    "MERGE (c:Entity:Concept {uuid: r.c_uuid}) ON CREATE SET c.name = r.concept_id, c.group_id = $g, "
                    "  c.created_at = $now, c.summary = '', c.labels = ['Concept'] "
                    "MERGE (p)-[e:RELATES_TO {uuid: r.uuid}]->(c) "
                    "ON CREATE SET e += r.props",
                    {"pu": node_uuid(gid, "patient:" + pid), "rows": chunk, "g": gid, "now": now},
                )
                with_emb = [{"uuid": r["uuid"], "emb": r["emb"]} for r in chunk if r["emb"]]
                if with_emb:
                    g.query(
                        "UNWIND $rows AS r MATCH ()-[e:RELATES_TO {uuid: r.uuid}]->() "
                        "SET e.fact_embedding = vecf32(r.emb)",
                        {"rows": with_emb},
                    )

    @staticmethod
    def _props(f: Fact, gid: str) -> dict[str, Any]:
        iso = lambda d: d.isoformat() if d else None  # noqa: E731
        return {
            "group_id": gid,
            "name": f.concept_id,
            "fact": fact_text(f),
            "episodes": [f.provenance.doc_id],
            "created_at": iso(f.recorded_at),
            "expired_at": iso(f.superseded_at),
            "valid_at": iso(f.valid_from),
            "invalid_at": graph_invalid_at(f),
            "window_end": None if f.kind in INTERVAL_KINDS else iso(f.valid_to),
            "reference_time": iso(f.valid_from),
            "fact_id": f.fact_id,
            "version": f.version,
            "patient_id": f.patient_id,
            "concept_id": f.concept_id,
            "kind": f.kind.value,
            "assertion": f.assertion,
            "subject": f.subject,
            "label_role": f.label_role.value,
            "extractor": f.provenance.extractor,
            "doc_id": f.provenance.doc_id,
            "fact_json": f.model_dump_json(),
        }

    def set_superseded(self, patient_id: str, fact_id: str, version: int, at: datetime) -> None:
        self._graph(patient_id).query(
            "MATCH ()-[e:RELATES_TO {uuid: $u}]->() SET e.expired_at = $at",
            {"u": edge_uuid(fact_id, version), "at": at.isoformat()},
        )

    # ------------------------------------------------------------------ read

    def versions(self, patient_id: str) -> list[Fact]:
        res = self._graph(patient_id).query(
            "MATCH (:Patient)-[e:RELATES_TO]->(:Concept) WHERE e.fact_json IS NOT NULL "
            "RETURN e.fact_json, e.expired_at, e.invalid_at, e.kind"
        )
        out = []
        for fact_json, expired_at, invalid_at, _kind in res.result_set:
            data = json.loads(fact_json)
            # expired_at is the source of truth for the end of system time.
            data["superseded_at"] = expired_at
            out.append(Fact.model_validate(data))
        return out

    def _graph_names(self) -> set[str]:
        return set(self.db.list_graphs())

    def patients(self) -> list[str]:
        prefix = f"{self.namespace}__"
        return sorted(g[len(prefix):] for g in self._graph_names() if g.startswith(prefix))

    def drop_patient(self, patient_id: str) -> None:
        if self.group_id(patient_id) in self._graph_names():
            self._graph(patient_id).delete()
        self._indexed.discard(self.group_id(patient_id))

    def drop_namespace(self) -> None:
        for p in self.patients():
            self.drop_patient(p)

    # ------------------------------------------------------------------ audits

    def foreign_edge_count(self) -> int:
        """Edges that are not Patient->Concept fact edges (e.g. a reported action linked to a lab)."""
        n = 0
        for p in self.patients():
            res = self._graph(p).query(
                "MATCH (a)-[e]->(b) WHERE NOT (a:Patient AND b:Concept AND type(e) = 'RELATES_TO') RETURN count(e)"
            )
            n += res.result_set[0][0]
        return n

    def raw_invalidations(self, patient_id: str) -> list[dict]:
        """Edge temporal fields as stored, to compare with what our reconciler wrote."""
        res = self._graph(patient_id).query(
            "MATCH (:Patient)-[e:RELATES_TO]->() RETURN e.uuid, e.fact_id, e.version, e.kind, e.invalid_at, "
            "e.expired_at, e.fact_json IS NOT NULL"
        )
        cols = ["uuid", "fact_id", "version", "kind", "invalid_at", "expired_at", "ours"]
        return [dict(zip(cols, r)) for r in res.result_set]

    def repair_edge(self, patient_id: str, uuid: str, invalid_at: str | None, expired_at: str | None) -> None:
        self._graph(patient_id).query(
            "MATCH ()-[e:RELATES_TO {uuid: $u}]->() SET e.invalid_at = $i, e.expired_at = $x",
            {"u": uuid, "i": invalid_at, "x": expired_at},
        )

    def tamper_for_test(self, patient_id: str, fact_id: str, version: int, invalid_at: str) -> None:
        """Simulate Graphiti's LLM invalidating an edge (used by test K5)."""
        self._graph(patient_id).query(
            "MATCH ()-[e:RELATES_TO {uuid: $u}]->() SET e.invalid_at = $i",
            {"u": edge_uuid(fact_id, version), "i": invalid_at},
        )
