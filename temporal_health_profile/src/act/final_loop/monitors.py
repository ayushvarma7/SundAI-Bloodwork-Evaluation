"""Loop monitors (designdoc2 P2-12): per pass and aggregated; written to the run record and panel stats."""
from __future__ import annotations

from collections import Counter


def new_pass_monitor() -> dict:
    return {"conflicts": 0, "routes": Counter(), "reask_keep": 0, "reask_change": 0, "reask_drop": 0,
            "deference_without_evidence": 0, "flips_toward_rule": 0, "rules_flagged": 0, "data_requests": 0,
            "data_yield": 0}


def finalize(m: dict) -> dict:
    out = dict(m)
    out["routes"] = dict(m["routes"])
    return out


def aggregate(passes: list[dict]) -> dict:
    agg = Counter()
    routes = Counter()
    for p in passes:
        m = p.get("monitors") or {}
        for k, v in m.items():
            if k == "routes":
                routes.update(v)
            elif isinstance(v, (int, float)):
                agg[k] += v
    return {**dict(agg), "routes": dict(routes), "passes": len(passes)}
