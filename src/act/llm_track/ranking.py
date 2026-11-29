"""Test ranking by expected information gain per cost (designdoc2 P2-8). Numbers are internal; the UI shows the
rank and the reason ("separates h1 from h2")."""
from __future__ import annotations

import math

BUCKET_WEIGHT = {"likely": 0.5, "possible": 0.3, "consider": 0.2}
LABEL_P = {"positive_likely": 0.8, "uncertain": 0.5, "negative_likely": 0.2}


def _h(ps: list[float]) -> float:
    return -sum(p * math.log2(p) for p in ps if p > 0)


def rank(hypotheses: list[dict], likelihoods: list[dict], test_costs: dict, *, bucket_weight: dict | None = None,
         label_p: dict | None = None) -> list[dict]:
    bw, lp = bucket_weight or BUCKET_WEIGHT, label_p or LABEL_P
    hs = [h for h in hypotheses if h.get("bucket") in bw]
    total = sum(bw[h["bucket"]] for h in hs)
    if not hs or total <= 0:
        return []
    prior = {h["hid"]: bw[h["bucket"]] / total for h in hs}
    names = {h["hid"]: h.get("name") or h["hid"] for h in hs}
    w = test_costs.get("weights", {})
    w_cost, w_wait = float(w.get("w_cost", 0.5)), float(w.get("w_wait", 0.3))
    out = []
    for t in likelihoods:
        given = {g["hid"]: lp.get(g["label"], 0.5) for g in t.get("given", []) if g["hid"] in prior}
        p = {hid: given.get(hid, 0.5) for hid in prior}
        p_pos = sum(prior[h] * p[h] for h in prior)
        h0 = _h(list(prior.values()))
        ig = 0.0
        if 0 < p_pos < 1:
            post_pos = [prior[h] * p[h] / p_pos for h in prior]
            post_neg = [prior[h] * (1 - p[h]) / (1 - p_pos) for h in prior]
            ig = h0 - (p_pos * _h(post_pos) + (1 - p_pos) * _h(post_neg))
        cost = test_costs.get("tests", {}).get(t["test_key"], test_costs.get("default", {"cost_tier": 1, "wait_days": 3}))
        score = ig / (1 + w_cost * float(cost.get("cost_tier", 1)) + w_wait * float(cost.get("wait_days", 3)) / 30)
        pair = max(((a, b) for a in p for b in p if a < b), key=lambda ab: abs(p[ab[0]] - p[ab[1]]), default=None)
        reason = (f"separates {names[pair[0]]} from {names[pair[1]]}" if pair and abs(p[pair[0]] - p[pair[1]]) > 0
                  else "does not separate the current hypotheses")
        out.append({"test_key": t["test_key"], "score": round(score, 4), "info_gain": round(ig, 4), "reason": reason})
    out.sort(key=lambda r: (-r["score"], r["test_key"]))
    for i, r in enumerate(out, start=1):
        r["rank"] = i
    return out
