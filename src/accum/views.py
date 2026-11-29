"""Bitemporal read views over the fact store (Phase 6).

Facts are read from the graph by direct Cypher (FactStore.versions) and filtered here deterministically.
Semantics:
  * known_at selects what the system believed: versions with recorded_at <= known_at < superseded_at.
  * valid_at selects what was true for the patient:
      - state (interval kinds): valid_from <= t < valid_to (None = open)
      - point kinds (measurement, event, reported, ...): happened by t (window start <= t)
  * a coarse-precision fact whose window overlaps t is returned with time_uncertain = True.
"""
from __future__ import annotations

from datetime import datetime
from typing import Iterable

from accum.factstore.base import FactStore
from accum.models import COARSE_PRECISIONS, INTERVAL_KINDS, Fact, FactKind, FactView, now_utc, utc


def _visible(versions: Iterable[Fact], known_at: datetime) -> list[Fact]:
    return [f for f in versions if f.recorded_at <= known_at and (f.superseded_at is None or known_at < f.superseded_at)]


def _overlaps(f: Fact, t: datetime) -> bool:
    return (f.valid_from is None or f.valid_from <= t) and (f.valid_to is None or t < f.valid_to)


def _valid_at(f: Fact, t: datetime) -> FactView | None:
    coarse = f.valid_precision in COARSE_PRECISIONS
    if f.kind in INTERVAL_KINDS:
        if not _overlaps(f, t):
            return None
        return FactView(fact=f, time_uncertain=coarse, closed=f.valid_to is not None)
    if f.valid_from is not None and f.valid_from > t:
        return None
    return FactView(fact=f, time_uncertain=coarse and _overlaps(f, t))


def _order(views: list[FactView]) -> list[FactView]:
    return sorted(
        views,
        key=lambda v: (v.fact.concept_id, v.fact.valid_from.isoformat() if v.fact.valid_from else "", v.fact.fact_id),
    )


class Views:
    def __init__(self, store: FactStore, registry=None):
        self.store = store
        self.registry = registry

    # ------------------------------------------------------------------ core views

    def as_of(self, patient_id: str, valid_at: datetime | None = None, known_at: datetime | None = None,
              kinds: list[FactKind] | None = None, include_inferred: bool = True) -> list[FactView]:
        t = utc(valid_at) or now_utc()
        k = utc(known_at) or now_utc()
        out = []
        for f in _visible(self.store.versions(patient_id), k):
            if kinds and f.kind not in kinds:
                continue
            if not include_inferred and f.is_inferred:
                continue
            v = _valid_at(f, t)
            if v is not None:
                out.append(v)
        return _order(out)

    def current(self, patient_id: str, **kw) -> list[FactView]:
        now = now_utc()
        return self.as_of(patient_id, valid_at=now, known_at=now, **kw)

    def as_known_at(self, patient_id: str, known_at: datetime, kinds: list[FactKind] | None = None,
                    include_inferred: bool = True) -> list[FactView]:
        k = utc(known_at)
        out = []
        for f in _visible(self.store.versions(patient_id), k):
            if kinds and f.kind not in kinds:
                continue
            if not include_inferred and f.is_inferred:
                continue
            out.append(FactView(fact=f, time_uncertain=f.valid_precision in COARSE_PRECISIONS,
                                closed=f.kind in INTERVAL_KINDS and f.valid_to is not None))
        return _order(out)

    def _matches(self, f: Fact, concept: str) -> bool:
        if f.concept_id == concept:
            return True
        c = concept.strip().lower()
        if f.item_key and f.item_key == c:
            return True
        if self.registry is not None and not concept.startswith("c."):
            hit = self.registry.find(concept, include_deprecated=True)
            if hit is not None and hit.concept_id == f.concept_id:
                return True
        return False

    def timeline(self, patient_id: str, concept: str) -> list[FactView]:
        """Every logical fact for a concept (or item, e.g. "metformin") in valid-time order.

        Each fact appears once, at its latest belief. Closed intervals are marked closed; facts that were
        retracted (superseded with no successor version) are kept and marked retracted.
        """
        latest: dict[str, Fact] = {}
        for f in self.store.versions(patient_id):
            if not self._matches(f, concept):
                continue
            cur = latest.get(f.fact_id)
            if cur is None or f.version > cur.version:
                latest[f.fact_id] = f
        views = [
            FactView(fact=f, time_uncertain=f.valid_precision in COARSE_PRECISIONS,
                     closed=f.kind in INTERVAL_KINDS and f.valid_to is not None,
                     retracted=f.superseded_at is not None)
            for f in latest.values()
        ]
        return sorted(views, key=lambda v: (v.fact.valid_from.isoformat() if v.fact.valid_from else "", v.fact.fact_id))

    def diff(self, patient_id: str, known_from: datetime, known_to: datetime | None = None) -> dict[str, list[Fact]]:
        """Facts added, closed or superseded between two system times (Part 2: "what changed since last loop")."""
        a, b = utc(known_from), utc(known_to) or now_utc()
        versions = self.store.versions(patient_id)
        by_id: dict[str, list[Fact]] = {}
        for f in versions:
            by_id.setdefault(f.fact_id, []).append(f)
        added, closed, superseded = [], [], []
        for fid, vs in by_id.items():
            vs.sort(key=lambda f: f.version)
            for i, f in enumerate(vs):
                if a < f.recorded_at <= b:
                    if f.version == 1:
                        added.append(f)
                    else:
                        closed.append(f)
            last = vs[-1]
            if last.superseded_at is not None and a < last.superseded_at <= b:
                superseded.append(last)
        key = lambda f: (f.recorded_at, f.fact_id)  # noqa: E731
        return {"added": sorted(added, key=key), "closed": sorted(closed, key=key),
                "superseded": sorted(superseded, key=key)}

    # ------------------------------------------------------------------ evidence

    @staticmethod
    def evidence(views: list[FactView]) -> list[FactView]:
        return [v for v in views if not v.fact.is_inferred]

    def evidence_view(self, view: str, *args, **kwargs) -> list[FactView]:
        """Any view with inferred kinds (hypothesis, plan, question, imputed) removed. Part 2's default."""
        fn = getattr(self, view)
        result = fn(*args, **kwargs)
        if isinstance(result, dict):
            return {k: [f for f in v if not f.is_inferred] for k, v in result.items()}  # type: ignore[return-value]
        return self.evidence(result)
