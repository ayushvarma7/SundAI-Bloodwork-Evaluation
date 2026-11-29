"""Map extracted names to registry concepts (Phase 8).

Order: exact name/alias -> ontology code -> embedding similarity (threshold AND margin over the runner-up).
No match means a provisional concept (Phase 9). Never force a rare finding onto the nearest common concept.
"""
from __future__ import annotations

from dataclasses import dataclass

from accum import config
from accum.embeddings import cosine
from accum.registry.dedupe import code_match, exact_match
from accum.registry.store import Concept


@dataclass
class Grounding:
    concept: Concept | None
    how: str | None
    score: float | None = None


class Grounder:
    def __init__(self, registry, embedder):
        self.registry = registry
        self.embedder = embedder
        self.threshold = float(config.get("grounding.embedding_threshold", 0.9))
        self.margin = float(config.get("grounding.embedding_margin", 0.03))

    def ground(self, name: str, *, kind: str | None = None, ontology: dict | None = None,
               aliases: list[str] | None = None) -> Grounding:
        live = self.registry.live()
        hit = exact_match([name, *(aliases or [])], live)
        if hit:
            return Grounding(hit, "name_or_alias", 1.0)
        hit = code_match(ontology or {}, live)
        if hit:
            return Grounding(hit, "ontology_code", 1.0)
        pool = [c for c in live if kind is None or c.kind.value == kind]
        if not pool:
            return Grounding(None, None)
        qv = self.embedder.embed([name])[0]
        scored = []
        for c in pool:
            vecs = self.embedder.embed(c.all_names())
            scored.append((max(cosine(qv, v) for v in vecs), c))
        scored.sort(key=lambda x: x[0], reverse=True)
        best, best_c = scored[0]
        runner = scored[1][0] if len(scored) > 1 else 0.0
        if best >= self.threshold and best - runner >= self.margin:
            return Grounding(best_c, "embedding", best)
        return Grounding(None, None, best)
