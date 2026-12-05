"""Digest: merge the doctors' drafts in code (designdoc2 P2-8). No LLM.

Action keys are family:target (action families + target aliases). Hypothesis keys use an HPO or ICD-10 code when
present, otherwise the normalized name. Support counts doctors, not items. An item is disputed when it is a split
(0 < support < ceil(of/2)), its variants disagree on priority, retest days or action type, its target appears in
incompatible families, or any doctor marked it can't-miss. Agreed items are kept as they are.
"""
from __future__ import annotations

import math
import re
from collections import Counter

from act.contracts import DigestItem

BUCKET_ORDER = ["likely", "possible", "consider"]


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (s or "").lower()).strip("_")


def norm_name(s: str) -> str:
    """Lower-case slug without parenthetical asides, so "Hypermobile Ehlers-Danlos syndrome (hEDS)" and
    "Hypermobile Ehlers-Danlos Syndrome" merge (real models add abbreviations; found on the first Gemini run).
    A name that is only a parenthetical keeps it."""
    return _slug(re.sub(r"\([^)]*\)", " ", s or "")) or _slug(s)


def action_key(cfg, a: dict) -> str:
    return f"{cfg.family(a['action_type'])}:{cfg.normalize_target(a.get('target'))}"


def hyp_key(h: dict) -> str:
    codes = h.get("codes") or {}
    hpo = sorted(c for c in (codes.get("hpo") or []) if c)
    if hpo:
        return "hyp:hpo:" + hpo[0].replace(":", "_")
    if codes.get("icd10"):
        return "hyp:icd10:" + str(codes["icd10"]).upper()
    return "hyp:" + norm_name(h.get("name", ""))


def variant_of(a: dict) -> dict:
    return {"action_type": a["action_type"], "priority": a.get("priority"), "retest_days": a.get("retest_days")}


def build_digest(cfg, drafts: list[dict]) -> list[DigestItem]:
    """drafts: the valid drafts (abstained seats excluded), each with doctor_id."""
    of = len(drafts)
    half = math.ceil(of / 2) if of else 1
    by_key: dict[str, DigestItem] = {}
    for d in drafts:
        seen: set[str] = set()
        for a in d.get("actions", []):
            k = action_key(cfg, a)
            it = by_key.setdefault(k, DigestItem(key=k, kind="action", support=0, of=of))
            if k not in seen:
                it.support += 1
                seen.add(k)
            it.draft_refs.append([d["doctor_id"], a["aid"]])
            it.items.append({**a, "_doctor": d["doctor_id"]})
        for h in d.get("hypotheses", []):
            k = hyp_key(h)
            it = by_key.setdefault(k, DigestItem(key=k, kind="hypothesis", support=0, of=of))
            if k not in seen:
                it.support += 1
                seen.add(k)
            it.cant_miss = it.cant_miss or bool(h.get("cant_miss"))
            it.draft_refs.append([d["doctor_id"], h["hid"]])
            it.items.append({**h, "_doctor": d["doctor_id"]})
    # variants
    for it in by_key.values():
        vs: list[dict] = []
        for x in it.items:
            v = variant_of(x) if it.kind == "action" else {"bucket": x.get("bucket")}
            if v not in vs:
                vs.append(v)
        it.variants = vs
    # incompatible families on the same target
    targets: dict[str, set[str]] = {}
    for it in by_key.values():
        if it.kind == "action":
            fam, tgt = it.key.split(":", 1)
            targets.setdefault(tgt, set()).add(fam)
    clash = {t for t, fams in targets.items() if any(frozenset((a, b)) in cfg.incompatible for a in fams for b in fams if a != b)}
    for it in by_key.values():
        split = 0 < it.support < half
        conflict_variants = len(it.variants) > 1
        incompatible = it.kind == "action" and it.key.split(":", 1)[1] in clash
        it.disputed = split or conflict_variants or incompatible or it.cant_miss
    return sorted(by_key.values(), key=lambda i: (i.kind, i.key))


def majority_variant(it: DigestItem, mode: str, cfg) -> dict:
    """Most common variant; ties go to the more conservative one in wellness mode (lower priority, longer interval)
    and to the more urgent one in clinical or mixed mode."""
    counts = Counter()
    for x in it.items:
        v = variant_of(x) if it.kind == "action" else {"bucket": x.get("bucket")}
        counts[tuple(sorted(v.items(), key=lambda kv: kv[0]))] += 1
    best = max(counts.values())
    tied = [dict(k) for k, n in counts.items() if n == best]

    def urgency(v):
        if it.kind == "hypothesis":
            return BUCKET_ORDER.index(v.get("bucket")) if v.get("bucket") in BUCKET_ORDER else 9
        rd = v.get("retest_days")
        return (cfg.priority_rank(v.get("priority")), rd if rd is not None else 10 ** 6)

    tied.sort(key=urgency)
    return tied[-1] if mode == "wellness" else tied[0]


def merged_item(it: DigestItem, variant: dict, cfg) -> dict:
    """One panel plan item (actions) from a digest item and the chosen variant."""
    first = next((x for x in it.items if variant_of(x) == variant), it.items[0])
    cites: list[str] = []
    supports: list[str] = []
    for x in it.items:
        for c in x.get("cites", []):
            if c not in cites:
                cites.append(c)
        for s in x.get("supports", []):
            if s not in supports:
                supports.append(s)
    fam, tgt = it.key.split(":", 1)
    return {"item_id": it.key, "key": it.key, "action_type": variant["action_type"], "family": fam, "target": tgt,
            "target_detail": first.get("target_detail"), "priority": variant.get("priority"),
            "retest_days": variant.get("retest_days"), "why": first.get("why", ""), "cites": cites,
            "supports": supports, "support": it.support, "of": it.of,
            "supporters": [list(r) for r in it.draft_refs], "person_text": None}


def merged_hypothesis(it: DigestItem, bucket: str) -> dict:
    first = it.items[0]
    fors, against = [], []
    for x in it.items:
        fors += [c for c in x.get("for", []) if c not in fors]
        against += [c for c in x.get("against", []) if c not in against]
    return {"item_id": it.key, "hid": it.key, "key": it.key, "name": first.get("name"), "codes": first.get("codes"),
            "bucket": bucket, "for": fors, "against": against, "cant_miss": it.cant_miss, "why": first.get("why", ""),
            "support": it.support, "of": it.of, "supporters": [list(r) for r in it.draft_refs]}


def aggregate_needs(drafts: list[dict]) -> list[dict]:
    out: dict[str, dict] = {}
    for d in drafts:
        for n in d.get("needs", []):
            k = norm_name(n.get("field", ""))
            if not k:
                continue
            e = out.setdefault(k, {**n, "field": k, "requested_by": []})
            if d["doctor_id"] not in e["requested_by"]:
                e["requested_by"].append(d["doctor_id"])
    return sorted(out.values(), key=lambda n: (-len(n["requested_by"]), n["field"]))
