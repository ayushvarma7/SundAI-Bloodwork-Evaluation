"""Rare-disease phenotype matcher, v0 (designdoc2 P2-5; ADR P2-005).

The patient's HPO set (present findings) is scored against a local disease -> HPO annotation subset built from
the HPO project's public phenotype.hpoa (config/hpo_annotations_subset.tsv). Score = Jaccard overlap.
Returns the top 5. The output is a matcher, not a diagnosis.
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from act.context.matcher import hpo_codes


@lru_cache(maxsize=4)
def load_annotations(path: str) -> tuple[dict, dict]:
    diseases: dict[str, set[str]] = defaultdict(set)
    names: dict[str, str] = {}
    p = Path(path)
    if not p.exists():
        return {}, {}
    for line in p.read_text().splitlines():
        if line.startswith("#") or line.startswith("database_id") or not line.strip():
            continue
        did, name, hpo, *_ = line.split("\t")
        diseases[did].add(hpo)
        names[did] = name
    return {k: frozenset(v) for k, v in diseases.items()}, names


def patient_hpo(facts: list[dict], concepts: dict[str, dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for f in facts:
        if f.get("assertion") != "present" or f.get("subject", "patient") != "patient":
            continue
        for code in hpo_codes(f, concepts):
            out[code].append(f["fact_id"])
    return dict(out)


def match(facts: list[dict], concepts: dict[str, dict], annotations_path: str | Path, top: int = 5) -> list[dict]:
    p_hpo = patient_hpo(facts, concepts)
    if not p_hpo:
        return []
    diseases, names = load_annotations(str(annotations_path))
    pset = set(p_hpo)
    scored = []
    for did, dset in diseases.items():
        shared = pset & dset
        if not shared:
            continue
        j = len(shared) / len(pset | dset)
        scored.append((-j, did, shared))
    scored.sort()
    return [{"disease_id": did, "name": names[did], "score": round(-nj, 4), "shared": sorted(sh),
             "fact_ids": sorted({fid for code in sh for fid in p_hpo[code]})} for nj, did, sh in scored[:top]]
