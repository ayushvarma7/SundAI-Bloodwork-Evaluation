"""Duplicate detection for concept proposals: name/alias, ontology code, embedding similarity."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from accum.embeddings import cosine
from accum.registry.store import ONTOLOGY_SYSTEMS, Concept, FieldProposal, normalize_name


@dataclass
class DedupeResult:
    verdict: Literal["exact", "near", "none"]
    concept_id: str | None = None
    similarity: float | None = None
    how: str | None = None


def exact_match(names: list[str], concepts: list[Concept]) -> Concept | None:
    wanted = {normalize_name(n) for n in names if n}
    for c in concepts:
        known = {normalize_name(n) for n in c.all_names()}
        known.add(normalize_name(c.concept_id.removeprefix("c.")))
        if wanted & known:
            return c
    return None


def code_match(ontology: dict, concepts: list[Concept]) -> Concept | None:
    for system in ONTOLOGY_SYSTEMS:
        code = (ontology or {}).get(system)
        if not code:
            continue
        for c in concepts:
            if c.ontology.get(system) and str(c.ontology[system]).strip().lower() == str(code).strip().lower():
                return c
    return None


# Words that do not identify a concept on their own (brand names, frequency, generic measure words).
_GENERIC = {"score", "level", "levels", "value", "daily", "nightly", "per", "day", "the", "of", "a", "an", "oura",
            "test", "result", "count", "measure", "measurement", "reported", "total", "average", "lowest", "highest"}


def _stem(w: str) -> str:
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


def name_tokens(name: str) -> frozenset[str]:
    words = normalize_name(name).replace("(", " ").replace(")", " ").replace("/", " ").split()
    return frozenset(_stem(w) for w in words if w not in _GENERIC)


def _initials(name: str) -> str:
    words = [w for w in normalize_name(name).replace("(", " ").replace(")", " ").split() if w not in ("of", "the", "and")]
    return "".join(w[0] for w in words) if len(words) >= 2 else ""


def lexical_near(names: list[str], concept: Concept) -> bool:
    """Subsumption ("readiness" vs "Oura readiness score") or acronym ("RHR" vs "resting heart rate")."""
    for a in names:
        ta = name_tokens(a)
        for b in concept.all_names():
            tb = name_tokens(b)
            if ta and tb and (ta <= tb or tb <= ta):
                small = ta if len(ta) <= len(tb) else tb
                if len(small) > 1 or len(next(iter(small))) >= 4:
                    return True
            for x, y in ((a, b), (b, a)):
                init = _initials(y)
                if not init:
                    continue
                compact = normalize_name(x).replace(" ", "")
                parts = normalize_name(x).replace("(", " ").replace(")", " ").split()
                for cand in {compact, *parts}:
                    if 3 <= len(cand) <= 6 and cand.isalpha() and cand == init:
                        return True
    return False


class Deduper:
    def __init__(self, registry, embedder, review_threshold: float):
        self.registry = registry
        self.embedder = embedder
        self.threshold = review_threshold

    def _vec(self, concept: Concept, kind: str, text: str) -> list[float]:
        store = self.registry.store
        v = store.cached_vector(concept.concept_id, concept.version, kind, text)
        if v is None:
            v = self.embedder.embed([text])[0]
            store.cache_vector(concept.concept_id, concept.version, kind, text, v)
        return v

    def similarity(self, proposal: FieldProposal, concept: Concept) -> float:
        p_names = [proposal.name, *proposal.aliases]
        p_name_vecs = self.embedder.embed(p_names)
        name_sim = max(
            cosine(pv, self._vec(concept, "name", n)) for pv in p_name_vecs for n in concept.all_names()
        )
        desc_sim = cosine(self.embedder.embed([proposal.description])[0], self._vec(concept, "desc", concept.description))
        return max(name_sim, desc_sim)

    def check(self, proposal: FieldProposal, concepts: list[Concept] | None = None) -> DedupeResult:
        concepts = [c for c in (concepts or self.registry.latest()) if c.status != "deprecated"]
        hit = exact_match([proposal.name, *proposal.aliases], concepts)
        if hit:
            return DedupeResult("exact", hit.concept_id, 1.0, "name_or_alias")
        hit = code_match(proposal.ontology, concepts)
        if hit:
            return DedupeResult("exact", hit.concept_id, 1.0, "ontology_code")
        for c in concepts:
            if lexical_near([proposal.name, *proposal.aliases], c):
                return DedupeResult("near", c.concept_id, None, "lexical")
        best, best_c = 0.0, None
        for c in concepts:
            s = self.similarity(proposal, c)
            if s > best:
                best, best_c = s, c
        if best_c is not None and best >= self.threshold:
            return DedupeResult("near", best_c.concept_id, best, "embedding")
        return DedupeResult("none", best_c.concept_id if best_c else None, best, None)
