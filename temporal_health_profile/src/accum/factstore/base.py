"""FactStore interface. Hides whether facts live in Graphiti/FalkorDB or in memory.

The store holds *fact versions*: (fact_id, version) records. A logical fact's belief history is the
sequence of its versions; a version's system-time interval is [recorded_at, superseded_at).
The only mutation allowed on a stored version is closing its system-time interval (superseded_at).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Iterable

from accum.models import Fact


class FactStore(ABC):
    namespace: str

    @abstractmethod
    def write_versions(self, facts: list[Fact], embeddings: dict[str, list[float]] | None = None) -> None:
        """Insert fact versions. Re-writing an existing (fact_id, version) is a no-op."""

    @abstractmethod
    def set_superseded(self, patient_id: str, fact_id: str, version: int, at: datetime) -> None:
        """Close the system-time interval of one stored version."""

    @abstractmethod
    def versions(self, patient_id: str) -> list[Fact]:
        """All stored versions for a patient (every system time)."""

    @abstractmethod
    def patients(self) -> list[str]: ...

    @abstractmethod
    def drop_patient(self, patient_id: str) -> None: ...

    @abstractmethod
    def drop_namespace(self) -> None: ...

    def all_versions(self) -> Iterable[Fact]:
        for p in self.patients():
            yield from self.versions(p)

    def find(self, patient_id: str, fact_id: str) -> list[Fact]:
        return sorted((f for f in self.versions(patient_id) if f.fact_id == fact_id), key=lambda f: f.version)

    def find_any(self, fact_id: str, patient_hint: str | None = None) -> list[Fact]:
        if patient_hint:
            return self.find(patient_hint, fact_id)
        for p in self.patients():
            hit = self.find(p, fact_id)
            if hit:
                return hit
        return []

    def count(self) -> int:
        return sum(1 for _ in self.all_versions())

    # Graph-level audit hooks (F4). Stores without graph structure have no foreign edges.
    def foreign_edge_count(self) -> int:
        return 0

    def raw_invalidations(self, patient_id: str) -> list[dict]:
        """Edges whose temporal fields were changed outside our reconciler (Phase 7 conflict check)."""
        return []

    def close(self) -> None:
        pass


class InMemoryFactStore(FactStore):
    def __init__(self, namespace: str = "mem"):
        self.namespace = namespace
        self._data: dict[str, dict[tuple[str, int], Fact]] = {}

    def write_versions(self, facts, embeddings=None):
        for f in facts:
            self._data.setdefault(f.patient_id, {}).setdefault((f.fact_id, f.version), f)

    def set_superseded(self, patient_id, fact_id, version, at):
        key = (fact_id, version)
        f = self._data[patient_id][key]
        self._data[patient_id][key] = f.model_copy(update={"superseded_at": at})

    def versions(self, patient_id):
        return list(self._data.get(patient_id, {}).values())

    def patients(self):
        return sorted(self._data)

    def drop_patient(self, patient_id):
        self._data.pop(patient_id, None)

    def drop_namespace(self):
        self._data.clear()
