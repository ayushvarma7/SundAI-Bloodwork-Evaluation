"""Personal baseline with the reference change value (designdoc2 P2-5).

Pairwise: the latest two values differ by more than RCV = sqrt(2) * z * sqrt(cv_a^2 + cv_i^2) (% of the earlier
value) -> rcv_change. Trend: at least trend_min_points consecutive values moving in one direction with a
cumulative change beyond the RCV -> rcv_trend. Output per concept: beyond_own_variation, within_noise, or
insufficient_history.
"""
from __future__ import annotations

from accum.models import utc
from act.context.biovariation import rcv_percent

INFERRED = {"hypothesis", "plan", "question", "imputed"}


def _series(facts: list[dict], concept: str) -> list[dict]:
    fs = [f for f in facts if f["concept_id"] == concept and f.get("kind") == "measurement"
          and f.get("assertion") == "present" and f.get("subject", "patient") == "patient" and f.get("valid_from")
          and isinstance(f.get("value"), (int, float)) and not isinstance(f.get("value"), bool)]
    return sorted(fs, key=lambda f: (utc(f["valid_from"]), f["fact_id"]))


def _values(series: list[dict]) -> list[float]:
    """Percent changes are only meaningful on the scale the CVs were measured on. Canonical units can be an
    affine conversion of the source's (HbA1c % -> mmol/mol), which distorts percent changes, so when every value
    in the series shares one source unit, the source's own values are used; otherwise the canonical values."""
    ou = {f.get("original_unit") for f in series}
    if len(ou) == 1 and None not in ou and "" not in ou:
        try:
            return [float(f["original_value"]) for f in series]
        except (TypeError, ValueError, KeyError):
            pass
    return [float(f["value"]) for f in series]


def assess_concept(series: list[dict], cv_i: float, cv_a: float, z: float = 1.96, trend_min_points: int = 3) -> dict:
    rcv = rcv_percent(cv_i, cv_a, z)
    if len(series) < 2:
        return {"status": "insufficient_history", "rcv_pct": rcv, "change_pct": None, "basis": None,
                "fact_ids": [f["fact_id"] for f in series], "direction": ""}
    vals = _values(series)
    a, b = vals[-2], vals[-1]
    pair = (b - a) / a * 100 if a else 0.0
    if abs(pair) > rcv:
        return {"status": "beyond_own_variation", "basis": "rcv_change", "change_pct": pair, "rcv_pct": rcv,
                "fact_ids": [series[-2]["fact_id"], series[-1]["fact_id"]], "direction": "↑" if pair > 0 else "↓"}
    # trend: the longest monotonic tail ending at the latest value
    sign = 1 if vals[-1] > vals[-2] else (-1 if vals[-1] < vals[-2] else 0)
    start = len(vals) - 1
    if sign != 0:
        while start > 0 and (vals[start] - vals[start - 1]) * sign > 0:
            start -= 1
    run = series[start:]
    if sign != 0 and len(run) >= trend_min_points:
        first, last = vals[start], vals[-1]
        cum = (last - first) / first * 100 if first else 0.0
        if abs(cum) > rcv:
            return {"status": "beyond_own_variation", "basis": "rcv_trend", "change_pct": cum, "rcv_pct": rcv,
                    "fact_ids": [f["fact_id"] for f in run], "direction": "↑" if cum > 0 else "↓"}
    return {"status": "within_noise", "basis": "rcv_change", "change_pct": pair, "rcv_pct": rcv,
            "fact_ids": [series[-2]["fact_id"], series[-1]["fact_id"]], "direction": ""}


def assess(facts: list[dict], biovariation: dict[str, dict], z: float = 1.96, trend_min_points: int = 3) -> dict[str, dict]:
    ev = [f for f in facts if f.get("kind") not in INFERRED]
    out = {}
    for cid, row in sorted(biovariation.items()):
        s = _series(ev, cid)
        if s:
            out[cid] = assess_concept(s, row["cv_i"], row["cv_a"], z, trend_min_points)
    return out
