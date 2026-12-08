"""The governed, versioned schema registry: ADD, EXTEND, SPLIT, MERGE, DEPRECATE (+ PROMOTE).

Every change writes a new concept version and an op-log row. Nothing is edited in place.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import yaml

from accum import config
from accum.models import FactKind, LabelRole, now_utc
from accum.registry import policy
from accum.registry.dedupe import Deduper, exact_match
from accum.registry.store import Concept, FieldProposal, RegistryResult, RegistryStore, normalize_name, slug

SEED_PATH = Path(__file__).parent / "seed" / "concepts.yaml"

Listener = Callable[[str, dict[str, Any]], None]


class Registry:
    def __init__(self, path: str | Path, embedder, seed: bool = True):
        self.store = RegistryStore(path)
        self.embedder = embedder
        self.deduper = Deduper(self, embedder, float(config.get("registry.dedupe_review_similarity", 0.8)))
        self.listeners: list[Listener] = []
        if seed and self.store.registry_version() == 0:
            self.load_seed()

    # ------------------------------------------------------------------ read

    @property
    def version(self) -> int:
        return self.store.registry_version()

    def get(self, concept_id: str, version: int | None = None) -> Concept | None:
        return self.store.get(concept_id, version)

    def latest(self) -> list[Concept]:
        return self.store.latest_all()

    def live(self) -> list[Concept]:
        """Concepts the extractor may use: active and provisional (never deprecated)."""
        return [c for c in self.latest() if c.is_live]

    def active(self) -> list[Concept]:
        return [c for c in self.latest() if c.status == "active"]

    def find(self, name: str, include_deprecated: bool = False) -> Concept | None:
        pool = self.latest() if include_deprecated else self.live()
        by_id = self.get(name) if name.startswith("c.") else None
        if by_id and (include_deprecated or by_id.is_live):
            return by_id
        return exact_match([name], pool)

    def resolve(self, concept_id: str) -> Concept | None:
        """Follow same_as links from merged concepts to the surviving concept."""
        seen = set()
        c = self.get(concept_id)
        while c and c.same_as and c.concept_id not in seen:
            seen.add(c.concept_id)
            c = self.get(c.same_as[0])
        return c

    def history(self, concept_id: str) -> list[Concept]:
        return self.store.history(concept_id)

    def reviews(self, status: str | None = "open") -> list[dict]:
        return self.store.reviews(status)

    def ops(self) -> list[dict]:
        return self.store.ops()

    # ------------------------------------------------------------------ write helpers

    def _emit(self, event: str, payload: dict[str, Any]) -> None:
        for fn in self.listeners:
            fn(event, payload)

    def _write(self, op: str, concept: Concept, created_by: str, reason: str | None, payload: dict | None = None) -> int:
        with self.store.db:
            op_id = self.store.log_op(op, concept.concept_id, concept.version, payload or {}, created_by, reason)
            self.store.insert_version(concept, op_id)
        self._emit(
            "schema_changed",
            {"op": op, "concept_id": concept.concept_id, "version": concept.version, "status": concept.status,
             "registry_version": op_id, "created_by": created_by},
        )
        return op_id

    def _new_id(self, name: str) -> str:
        base = "c." + slug(name)
        cid, n = base, 2
        while self.get(cid) is not None:
            cid, n = f"{base}_{n}", n + 1
        return cid

    def _next(self, concept: Concept, **changes: Any) -> Concept:
        data = concept.model_dump()
        data.update(changes)
        data["version"] = concept.version + 1
        data["created_at"] = now_utc()
        return Concept.model_validate(data)

    def _queue(self, op: str, payload: dict, reason: str, requested_by: str, pointer: str | None = None,
               similarity: float | None = None) -> RegistryResult:
        with self.store.db:
            rid = self.store.enqueue_review(op, payload, reason, requested_by, pointer, similarity)
        self._emit("review_requested", {"review_id": rid, "op": op, "reason": reason, "pointer": pointer})
        return RegistryResult(status="review", reason=reason, pointer=pointer, review_id=rid, similarity=similarity)

    # ------------------------------------------------------------------ seed

    def load_seed(self, path: Path = SEED_PATH) -> None:
        data = yaml.safe_load(path.read_text())
        for raw in data["concepts"]:
            c = Concept.model_validate({**raw, "status": "active", "created_by": "seed", "version": 1})
            self._write("ADD", c, "seed", "seed catalogue", {"seed": True})

    # ------------------------------------------------------------------ ADD

    def add(
        self,
        proposal: FieldProposal | dict,
        *,
        created_by: str,
        reason: str | None = None,
        initial_status: str = "active",
        approved_by: str | None = None,
        force_review: str | None = None,
    ) -> RegistryResult:
        p = proposal if isinstance(proposal, FieldProposal) else FieldProposal.model_validate(proposal)
        payload = {"proposal": p.model_dump(mode="json"), "created_by": created_by, "reason": reason,
                   "initial_status": initial_status}
        decision = policy.decide("ADD", name=p.name, description=p.description)
        if decision.action == "reject":
            return RegistryResult(status="rejected", reason=decision.reason)
        dup = self.deduper.check(p)
        if dup.verdict == "exact":
            return RegistryResult(
                status="rejected", reason=f"duplicate of {dup.concept_id} ({dup.how})", pointer=dup.concept_id,
                similarity=dup.similarity,
            )
        if not approved_by:
            if dup.verdict == "near":
                return self._queue("ADD", payload, f"near-duplicate of {dup.concept_id}", created_by,
                                   dup.concept_id, dup.similarity)
            if force_review:
                return self._queue("ADD", payload, force_review, created_by)
        concept = Concept(
            concept_id=p.concept_id or self._new_id(p.name),
            version=1,
            status=initial_status if not approved_by else "active",
            name=p.name,
            aliases=p.aliases,
            kind=p.kind,
            label_role=p.label_role,
            value_type=p.value_type,
            canonical_unit=p.canonical_unit,
            description=p.description,
            ontology=p.ontology,
            scale=p.scale,
            created_by=created_by,
            reason=reason,
        )
        if self.get(concept.concept_id) is not None:
            return RegistryResult(status="rejected", reason=f"concept_id {concept.concept_id} exists",
                                  pointer=concept.concept_id)
        self._write("ADD", concept, created_by, reason, payload)
        if concept.status == "active":
            self._emit("concept_activated", {"concept_id": concept.concept_id, "version": concept.version})
        return RegistryResult(status=concept.status, concept_id=concept.concept_id, version=1,
                              similarity=dup.similarity)

    # ------------------------------------------------------------------ EXTEND

    def extend(
        self,
        concept_id: str,
        *,
        created_by: str,
        reason: str | None = None,
        aliases: list[str] | None = None,
        value_type: dict[str, Any] | None = None,
        description: str | None = None,
        ontology: dict[str, str | None] | None = None,
        canonical_unit: str | None = None,
    ) -> RegistryResult:
        c = self.get(concept_id)
        if c is None:
            return RegistryResult(status="rejected", reason=f"unknown concept {concept_id}")
        changes: dict[str, Any] = {}
        if aliases:
            known = {normalize_name(n) for n in c.all_names()}
            new = [a for a in aliases if normalize_name(a) not in known]
            if new:
                changes["aliases"] = [*c.aliases, *new]
        if value_type:
            changes["value_type"] = {**c.value_type, **value_type}
        if description:
            changes["description"] = description
        if ontology:
            changes["ontology"] = {**c.ontology, **{k: v for k, v in ontology.items() if v}}
        if canonical_unit:
            changes["canonical_unit"] = canonical_unit
        if not changes:
            return RegistryResult(status=c.status, concept_id=c.concept_id, version=c.version, reason="no change")
        if policy.blocklisted(description or "", *(aliases or [])):
            return RegistryResult(status="rejected", reason="blocklisted")
        nxt = self._next(c, **changes)
        self._write("EXTEND", nxt, created_by, reason, {"changes": changes})
        return RegistryResult(status=nxt.status, concept_id=nxt.concept_id, version=nxt.version)

    # ------------------------------------------------------------------ SPLIT / MERGE (review by policy)

    def split(self, concept_id: str, into: list[FieldProposal | dict], *, created_by: str, reason: str,
              approved_by: str | None = None) -> list[RegistryResult]:
        c = self.get(concept_id)
        if c is None:
            return [RegistryResult(status="rejected", reason=f"unknown concept {concept_id}")]
        parts = [p if isinstance(p, FieldProposal) else FieldProposal.model_validate(p) for p in into]
        if not approved_by:
            return [self._queue("SPLIT", {"concept_id": concept_id, "into": [p.model_dump(mode="json") for p in parts]},
                                "SPLIT always needs review", created_by, concept_id)]
        results = []
        for p in parts:
            nc = Concept(
                concept_id=p.concept_id or self._new_id(p.name), name=p.name, aliases=p.aliases, kind=p.kind,
                label_role=p.label_role, value_type=p.value_type, canonical_unit=p.canonical_unit,
                description=p.description, ontology=p.ontology, scale=p.scale, created_by=created_by, reason=reason,
                supersedes=concept_id, status="active",
            )
            self._write("SPLIT", nc, created_by, reason, {"from": concept_id, "approved_by": approved_by})
            self._emit("concept_activated", {"concept_id": nc.concept_id, "version": 1})
            results.append(RegistryResult(status="active", concept_id=nc.concept_id, version=1))
        dep = self._next(c, status="deprecated")
        self._write("SPLIT", dep, created_by, reason, {"into": [r.concept_id for r in results], "approved_by": approved_by})
        return results

    def merge(self, source_id: str, target_id: str, *, created_by: str, reason: str,
              approved_by: str | None = None) -> RegistryResult:
        src, tgt = self.get(source_id), self.get(target_id)
        if src is None or tgt is None:
            return RegistryResult(status="rejected", reason="unknown concept")
        if not approved_by:
            return self._queue("MERGE", {"source": source_id, "target": target_id}, "MERGE always needs review",
                               created_by, target_id)
        # Source keeps its id (old facts keep their concept_id) and gains a same_as link; it leaves the live schema.
        merged = self._next(src, same_as=[target_id], status="deprecated")
        self._write("MERGE", merged, created_by, reason, {"target": target_id, "approved_by": approved_by})
        self.extend(target_id, created_by=created_by, reason=f"merge of {source_id}", aliases=src.all_names())
        t = self.get(target_id)
        return RegistryResult(status=t.status, concept_id=target_id, version=t.version)

    # ------------------------------------------------------------------ DEPRECATE / PROMOTE

    def deprecate(self, concept_id: str, *, created_by: str, reason: str) -> RegistryResult:
        c = self.get(concept_id)
        if c is None:
            return RegistryResult(status="rejected", reason=f"unknown concept {concept_id}")
        nxt = self._next(c, status="deprecated")
        self._write("DEPRECATE", nxt, created_by, reason)
        return RegistryResult(status="deprecated", concept_id=concept_id, version=nxt.version)

    def promote(self, concept_id: str, *, created_by: str, reason: str,
                ontology: dict[str, str | None] | None = None) -> RegistryResult:
        c = self.get(concept_id)
        if c is None or c.status not in ("provisional", "proposed"):
            return RegistryResult(status="rejected", reason=f"{concept_id} is not provisional")
        onto = {**c.ontology, **{k: v for k, v in (ontology or {}).items() if v}}
        nxt = self._next(c, status="active", ontology=onto)
        self._write("PROMOTE", nxt, created_by, reason)
        self._emit("concept_activated", {"concept_id": concept_id, "version": nxt.version})
        return RegistryResult(status="active", concept_id=concept_id, version=nxt.version)

    # ------------------------------------------------------------------ review workflow

    def approve(self, review_id: int, reviewer: str, as_alias_of: str | None = None) -> RegistryResult | list[RegistryResult]:
        item = next((r for r in self.store.reviews(None) if r["review_id"] == review_id), None)
        if item is None or item["status"] != "open":
            return RegistryResult(status="rejected", reason=f"review {review_id} is not open")
        p = item["payload"]
        if item["op"] == "ADD":
            proposal = FieldProposal.model_validate(p["proposal"])
            if as_alias_of:
                res = self.extend(as_alias_of, created_by=reviewer, reason=f"review {review_id}: alias",
                                  aliases=[proposal.name, *proposal.aliases])
            else:
                res = self.add(proposal, created_by=p["created_by"], reason=p.get("reason"),
                               initial_status="active", approved_by=reviewer)
        elif item["op"] == "MERGE":
            res = self.merge(p["source"], p["target"], created_by=reviewer, reason=f"review {review_id}",
                             approved_by=reviewer)
        elif item["op"] == "SPLIT":
            res = self.split(p["concept_id"], p["into"], created_by=reviewer, reason=f"review {review_id}",
                             approved_by=reviewer)
        else:
            res = RegistryResult(status="rejected", reason=f"cannot approve op {item['op']}")
        with self.store.db:
            self.store.resolve_review(review_id, "approved", reviewer, "alias" if as_alias_of else "applied")
        return res

    def reject(self, review_id: int, reviewer: str, reason: str) -> None:
        with self.store.db:
            self.store.resolve_review(review_id, "rejected", reviewer, reason)

    # ------------------------------------------------------------------ helpers for callers

    def label_role_for(self, concept_id: str) -> LabelRole:
        c = self.get(concept_id)
        return c.label_role if c else LabelRole.INPUT

    def kind_for(self, concept_id: str) -> FactKind | None:
        c = self.get(concept_id)
        return c.kind if c else None
