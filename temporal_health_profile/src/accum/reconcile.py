"""Deterministic temporal reconciliation by fact kind (Phase 7).

| kind                        | new fact for the same concept       | action                                   |
| state                       | different value, later valid_from   | close old valid_to at new valid_from     |
| state                       | "entered in error" / correction     | supersede the wrong fact, insert nothing |
| measurement, event, reported| any                                 | append, never close                      |
| hypothesis, plan, question  | any                                 | append, skipped by reconciliation        |

Closing a state is bitemporal: the believed version is superseded (system time closes) and a new version
with the closed valid interval is recorded. The chain of a state is recomputed from scratch on every
change, which makes the result independent of ingestion order (test K4).
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from accum.events import Outbox
from accum.factstore.base import FactStore
from accum.factstore.graphiti_store import graph_invalid_at
from accum.ids import canonical_json
from accum.models import INTERVAL_KINDS, Fact, FactKind, now_utc, utc


@dataclass
class Correction:
    """A source statement that an earlier state fact was wrong ("entered in error")."""

    patient_id: str
    concept_id: str
    item_key: str | None
    subject: str
    authored_at: datetime | None  # facts valid before this are the ones being corrected
    doc_id: str
    note: str = ""


@dataclass
class ReconcileResult:
    written: list[str] = field(default_factory=list)
    closed: list[str] = field(default_factory=list)
    superseded: list[str] = field(default_factory=list)
    skipped_existing: list[str] = field(default_factory=list)


def _sig(f: Fact) -> str:
    """What makes two state facts 'the same value'."""
    return canonical_json([f.assertion, f.value, f.unit])


def _n(v) -> str:
    return " ".join(str(v).lower().replace("-", " ").split())


def _compatible(a_assert: str, a_val, b_assert: str, b_val) -> bool:
    """Same state, allowing a less specific restatement ("tolerating metformin" after "metformin 500 mg")."""
    if a_assert != b_assert:
        return False
    if isinstance(a_val, dict) and isinstance(b_val, dict):
        for k in set(a_val) & set(b_val):
            x, y = a_val[k], b_val[k]
            if x in (None, "") or y in (None, ""):
                continue
            if _n(x) != _n(y):
                return False
        return True
    return canonical_json(a_val) == canonical_json(b_val)


def _effective(chain: list[Fact]) -> list[tuple[str, object]]:
    """Carry forward the most specific compatible value along a valid-time-ordered chain."""
    out: list[tuple[str, object]] = []
    for i, f in enumerate(chain):
        if i and _compatible(out[-1][0], out[-1][1], f.assertion, f.value):
            prev = out[-1][1]
            if isinstance(prev, dict) and isinstance(f.value, dict):
                merged = dict(prev)
                merged.update({k: v for k, v in f.value.items() if v not in (None, "")})
                out.append((f.assertion, merged))
                continue
        out.append((f.assertion, f.value))
    return out


def _chain_key(f: Fact) -> tuple:
    return f.logical_key()


def _sort_key(f: Fact):
    return (f.valid_from is not None, f.valid_from or datetime.min, f.fact_id)


class Reconciler:
    def __init__(self, store: FactStore, outbox: Outbox, sidecar_path: str | Path):
        self.store = store
        self.outbox = outbox
        self.db = sqlite3.connect(sidecar_path, check_same_thread=False)
        self._meta: dict = {}
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS retractions (
                patient_id TEXT NOT NULL, concept_id TEXT NOT NULL, item_key TEXT, subject TEXT NOT NULL,
                authored_at TEXT, doc_id TEXT NOT NULL, note TEXT, recorded_at TEXT NOT NULL,
                PRIMARY KEY (patient_id, concept_id, item_key, subject, doc_id)
            );
            CREATE TABLE IF NOT EXISTS reconcile_conflicts (
                id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id TEXT, fact_id TEXT, edge_uuid TEXT,
                kind TEXT, graph_invalid_at TEXT, graph_expired_at TEXT, rule_valid_to TEXT,
                rule_superseded_at TEXT, resolution TEXT NOT NULL, at TEXT NOT NULL
            );
            """
        )

    # ------------------------------------------------------------------ belief helpers

    def _believed(self, patient_id: str) -> dict[str, Fact]:
        """Latest version of every logical fact that is still believed (not superseded)."""
        latest: dict[str, Fact] = {}
        for f in self.store.versions(patient_id):
            cur = latest.get(f.fact_id)
            if cur is None or f.version > cur.version:
                latest[f.fact_id] = f
        return {k: v for k, v in latest.items() if v.superseded_at is None}

    def _retractions(self, patient_id: str) -> list[Correction]:
        rows = self.db.execute(
            "SELECT patient_id, concept_id, item_key, subject, authored_at, doc_id, note FROM retractions "
            "WHERE patient_id = ?", (patient_id,)
        ).fetchall()
        return [Correction(r[0], r[1], r[2], r[3], utc(r[4]), r[5], r[6] or "") for r in rows]

    @staticmethod
    def _retracted_by(f: Fact, corrections: list[Correction]) -> Correction | None:
        if f.kind not in INTERVAL_KINDS:
            return None
        for c in corrections:
            if (c.concept_id == f.concept_id and c.subject == f.subject
                    and (c.item_key or "") == (f.item_key or "")
                    and (c.authored_at is None or f.valid_from is None or f.valid_from < c.authored_at)):
                return c
        return None

    # ------------------------------------------------------------------ main entry

    def apply(self, facts: list[Fact], corrections: list[Correction] | None = None,
              at: datetime | None = None, embeddings: dict[str, list[float]] | None = None,
              doc_meta: dict | None = None) -> ReconcileResult:
        """doc_meta ({source, doc_type}) is copied into every outbox event so Part 2 triggers can filter (R4)."""
        res = ReconcileResult()
        self._meta = dict(doc_meta or {})
        corrections = corrections or []
        patients = {f.patient_id for f in facts} | {c.patient_id for c in corrections}
        for pid in sorted(patients):
            self._apply_patient(
                pid, [f for f in facts if f.patient_id == pid], [c for c in corrections if c.patient_id == pid],
                at, res, embeddings,
            )
        return res

    def _apply_patient(self, pid: str, facts: list[Fact], corrections: list[Correction], at: datetime | None,
                       res: ReconcileResult, embeddings) -> None:
        existing_ids = {f.fact_id for f in self.store.versions(pid)}
        # 1. persist new corrections (idempotent)
        for c in corrections:
            with self.db:
                self.db.execute(
                    "INSERT OR IGNORE INTO retractions VALUES (?,?,?,?,?,?,?,?)",
                    (c.patient_id, c.concept_id, c.item_key, c.subject,
                     c.authored_at.isoformat() if c.authored_at else None, c.doc_id, c.note,
                     (at or now_utc()).isoformat()),
                )
        all_corrections = self._retractions(pid)

        # 2. new facts (skip ones we already hold: idempotent ingestion)
        new: list[Fact] = []
        seen: set[str] = set()
        for f in facts:
            if f.fact_id in existing_ids or f.fact_id in seen:
                res.skipped_existing.append(f.fact_id)
                continue
            seen.add(f.fact_id)
            new.append(f)

        believed = self._believed(pid)

        # 3. retract believed facts hit by a correction (forward order case)
        for fid, f in list(believed.items()):
            c = self._retracted_by(f, all_corrections)
            if c is not None:
                when = max(at or f.recorded_at, f.recorded_at)
                self.store.set_superseded(pid, f.fact_id, f.version, when)
                self.outbox.emit("superseded_fact", patient_id=pid, fact_id=f.fact_id,
                                 payload={"reason": "entered_in_error", "by_doc": c.doc_id, "version": f.version,
                                          "kind": f.kind.value, **self._meta},
                                 at=when)
                res.superseded.append(f.fact_id)
                del believed[fid]

        # 4. new facts hit by a stored correction are recorded and immediately superseded (reverse order case)
        to_write: list[Fact] = []
        retracted_new: list[Fact] = []
        for f in new:
            c = self._retracted_by(f, all_corrections)
            if c is not None:
                retracted_new.append(f)
            else:
                to_write.append(f)

        # 5. recompute state chains touched by new facts or by retractions
        touched = {_chain_key(f) for f in to_write if f.kind in INTERVAL_KINDS}
        touched |= {_chain_key(f) for f in retracted_new if f.kind in INTERVAL_KINDS}
        touched |= {(c.patient_id, c.concept_id, c.subject, "", c.item_key or "") for c in corrections}
        touched |= {
            k for k in {_chain_key(f) for f in believed.values() if f.kind in INTERVAL_KINDS}
            if any(k[1] == c.concept_id and k[4] == (c.item_key or "") for c in corrections)
        }
        new_by_id = {f.fact_id: f for f in to_write}
        updates: list[tuple[Fact, Fact]] = []  # (old believed version, new version)
        for key in touched:
            chain = [f for f in believed.values() if f.kind in INTERVAL_KINDS and _chain_key(f) == key]
            chain += [f for f in to_write if f.kind in INTERVAL_KINDS and _chain_key(f) == key]
            chain.sort(key=_sort_key)
            eff = _effective(chain)
            for i, f in enumerate(chain):
                desired = f.attributes.get("explicit_valid_to")
                desired = utc(desired) if desired else None
                for j in range(i + 1, len(chain)):
                    g = chain[j]
                    if g.valid_from is None:
                        continue
                    later = f.valid_from is None or g.valid_from > f.valid_from
                    if later and not _compatible(eff[i][0], eff[i][1], eff[j][0], eff[j][1]):
                        desired = g.valid_from if desired is None else min(desired, g.valid_from)
                        break
                if desired == f.valid_to:
                    continue
                if f.fact_id in new_by_id:
                    new_by_id[f.fact_id] = new_by_id[f.fact_id].model_copy(update={"valid_to": desired})
                else:
                    when = max(at or f.recorded_at, f.recorded_at)
                    nv = f.model_copy(update={"valid_to": desired, "version": f.version + 1, "recorded_at": when,
                                              "superseded_at": None})
                    Fact.model_validate(nv.model_dump())  # re-validate (C1)
                    updates.append((f, nv))

        # 6. write
        final_new = [new_by_id[f.fact_id] for f in to_write]
        final_retracted = []
        for f in retracted_new:
            when = max(at or f.recorded_at, f.recorded_at)
            final_retracted.append(f.model_copy(update={"superseded_at": when}))
        self.store.write_versions(final_new + final_retracted + [nv for _, nv in updates], embeddings)
        for old, nv in updates:
            self.store.set_superseded(pid, old.fact_id, old.version, nv.recorded_at)
        for f in final_new + final_retracted:
            self.outbox.emit("new_fact", patient_id=pid, fact_id=f.fact_id,
                             payload={"concept_id": f.concept_id, "kind": f.kind.value, "doc_id": f.provenance.doc_id,
                                      **self._meta},
                             at=f.recorded_at)
            res.written.append(f.fact_id)
        for f in final_retracted:
            self.outbox.emit("superseded_fact", patient_id=pid, fact_id=f.fact_id,
                             payload={"reason": "entered_in_error", "version": f.version, "kind": f.kind.value,
                                      **self._meta}, at=f.superseded_at)
            res.superseded.append(f.fact_id)
        for old, nv in updates:
            self.outbox.emit("closed_fact", patient_id=pid, fact_id=nv.fact_id,
                             payload={"concept_id": nv.concept_id, "valid_to": nv.valid_to, "old_version": old.version,
                                      "new_version": nv.version, "kind": nv.kind.value, **self._meta},
                             at=nv.recorded_at)
            res.closed.append(nv.fact_id)

    def retract_fact(self, patient_id: str, fact_id: str, *, at: datetime, reason: str, by_doc: str,
                     doc_meta: dict | None = None) -> bool:
        """Supersede one believed fact by id (system-time close), e.g. a lab value a clinician marks as wrong
        or entered in error (Part 2 FB4). Works for every kind, including append-only measurements."""
        believed = self._believed(patient_id)
        f = believed.get(fact_id)
        if f is None:
            return False
        when = max(at, f.recorded_at)
        self.store.set_superseded(patient_id, f.fact_id, f.version, when)
        self.outbox.emit("superseded_fact", patient_id=patient_id, fact_id=f.fact_id,
                         payload={"reason": reason, "by_doc": by_doc, "version": f.version, "kind": f.kind.value,
                                  "concept_id": f.concept_id, **(doc_meta or {})}, at=when)
        return True

    # ------------------------------------------------------------------ Graphiti conflict check

    def check_graph_conflicts(self, patient_id: str) -> list[dict]:
        """Compare temporal fields on graph edges with what the rules wrote; rules win (logged + repaired)."""
        conflicts = []
        rule = {(f.fact_id, f.version): f for f in self.store.versions(patient_id)}
        for edge in self.store.raw_invalidations(patient_id):
            if not edge.get("ours"):
                conflicts.append({"edge_uuid": edge["uuid"], "fact_id": None, "kind": edge.get("kind"),
                                  "resolution": "foreign edge (not written by reconciler); excluded from views"})
                continue
            f = rule.get((edge["fact_id"], edge["version"]))
            if f is None:
                continue
            want_inv = graph_invalid_at(f)
            want_exp = f.superseded_at.isoformat() if f.superseded_at else None
            if edge["invalid_at"] != want_inv:
                conflicts.append({
                    "edge_uuid": edge["uuid"], "fact_id": f.fact_id, "kind": f.kind.value,
                    "graph_invalid_at": edge["invalid_at"], "graph_expired_at": edge["expired_at"],
                    "rule_valid_to": want_inv, "rule_superseded_at": want_exp,
                    "resolution": "restored rule values" + (
                        " (measurements are never invalidated)" if f.kind == FactKind.MEASUREMENT else ""),
                })
                if hasattr(self.store, "repair_edge"):
                    self.store.repair_edge(patient_id, edge["uuid"], want_inv, edge["expired_at"])
        for c in conflicts:
            with self.db:
                self.db.execute(
                    "INSERT INTO reconcile_conflicts (patient_id, fact_id, edge_uuid, kind, graph_invalid_at, "
                    "graph_expired_at, rule_valid_to, rule_superseded_at, resolution, at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (patient_id, c.get("fact_id"), c["edge_uuid"], c.get("kind"), c.get("graph_invalid_at"),
                     c.get("graph_expired_at"), c.get("rule_valid_to"), c.get("rule_superseded_at"), c["resolution"],
                     now_utc().isoformat()),
                )
            self.outbox.emit("reconcile_conflict", patient_id=patient_id, fact_id=c.get("fact_id"),
                             payload={k: v for k, v in c.items() if k != "fact_id"})
        return conflicts

    def conflicts(self) -> list[dict]:
        cols = ["id", "patient_id", "fact_id", "edge_uuid", "kind", "graph_invalid_at", "graph_expired_at",
                "rule_valid_to", "rule_superseded_at", "resolution", "at"]
        return [dict(zip(cols, r)) for r in self.db.execute(f"SELECT {', '.join(cols)} FROM reconcile_conflicts")]
