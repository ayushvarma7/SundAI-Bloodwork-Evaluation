"""Bipartite matching into plan entries (designdoc2 P2-11). Side-agnostic: two items link when they share a key,
when one has (family, *) and the other has the same family, or when they name the same target in incompatible
families. Each connected component is one entry; unmatched items are single-source entries. Items in the
unknown family are never matched."""
from __future__ import annotations

from act.consolidate.normalize import CItem


def linked(a: CItem, b: CItem, incompatible: set[frozenset], unknown: str) -> bool:
    if a.side == b.side:
        return False
    for fa, ta in a.keys:
        for fb, tb in b.keys:
            if unknown in (fa, fb):
                continue
            if fa == fb and (ta == tb or ta == "*" or tb == "*"):
                return True
            if ta == tb and ta != "*" and frozenset((fa, fb)) in incompatible:
                return True
    return False


def components(items: list[CItem], incompatible: set[frozenset], unknown: str) -> list[list[CItem]]:
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if linked(items[i], items[j], incompatible, unknown):
                parent[find(i)] = find(j)
    groups: dict[int, list[CItem]] = {}
    for i, it in enumerate(items):
        groups.setdefault(find(i), []).append(it)
    return [sorted(g, key=lambda x: x.uid) for g in groups.values()]
