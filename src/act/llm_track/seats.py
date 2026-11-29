"""Seat filling (designdoc2 5.7, P2-5): the depth picks the seat set; for each seat the first candidate whose
`when` holds wins, otherwise the default."""
from __future__ import annotations

from act.llm_track.expr import evaluate


def seat_set(seats_cfg: dict, depth: str, mode: str) -> list[int]:
    d = seats_cfg["depths"][depth]
    if isinstance(d, dict):
        return list(d.get(mode) or d.get("clinical") or [])
    return list(d)


def fill(seats_cfg: dict, depth: str, mode: str, flags: dict) -> dict[int, str]:
    env = {"mode": mode, "flags": flags, "depth": depth}
    out: dict[int, str] = {}
    by_seat = {s["seat"]: s for s in seats_cfg["seats"]}
    for n in seat_set(seats_cfg, depth, mode):
        cands = by_seat[n]["candidates"]
        pick = next((c["doctor"] for c in cands if c.get("when") and evaluate(c["when"], env)), None)
        if pick is None:
            pick = next((c["doctor"] for c in cands if c.get("default")), None)
        if pick is not None:
            out[n] = pick
    return out
