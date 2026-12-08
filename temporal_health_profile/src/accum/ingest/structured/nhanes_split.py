"""Fixed train / valid / test split of the NHANES adults (ADR P2-014, VibeCoded PR-004).

Each adult's split is a pure function of its SEQN: sha256("<salt>|<SEQN>") mapped to [0, 1) and bucketed by the
configured ratios. It never depends on row order, the sampling seed or a rebuild of the CSV, and a SEQN never
moves between splits. Salt and ratios live in config.yaml (`nhanes.split`).

Who reads what:
  test   the evals only (reported numbers); nothing is tuned on it
  valid  choosing between models, prompts and thresholds (`--nhanes-split valid`)
  train  pytest fixtures, demos, the app, any inspection
"""
from __future__ import annotations

import csv
import hashlib
from pathlib import Path

from accum import config

SPLITS = ("train", "valid", "test")
DEFAULT_SALT = "a2a-nhanes-2017-2020-v1"
DEFAULT_RATIOS = {"train": 0.70, "valid": 0.15, "test": 0.15}


def split_config() -> dict:
    cfg = config.get("nhanes.split") or {}
    ratios = {k: float(v) for k, v in (cfg.get("ratios") or DEFAULT_RATIOS).items()}
    if set(ratios) != set(SPLITS) or abs(sum(ratios.values()) - 1.0) > 1e-9:
        raise ValueError(f"nhanes.split.ratios must give {SPLITS} summing to 1, got {ratios}")
    return {"salt": cfg.get("salt", DEFAULT_SALT), "ratios": ratios,
            "file": cfg.get("file", "config/splits/nhanes_2017_2020.csv")}


def _unit(seqn: str, salt: str) -> float:
    key = f"{salt}|{int(float(seqn))}".encode()
    return int(hashlib.sha256(key).hexdigest()[:15], 16) / 16 ** 15


def split_of(seqn: str, salt: str | None = None, ratios: dict | None = None) -> str:
    sc = split_config() if salt is None or ratios is None else {}
    salt = salt if salt is not None else sc["salt"]
    ratios = ratios if ratios is not None else sc["ratios"]
    u, edge = _unit(seqn, salt), 0.0
    for name in SPLITS:
        edge += ratios[name]
        if u < edge:
            return name
    return SPLITS[-1]


def rows_in_split(rows: list[dict[str, str]], split: str) -> list[dict[str, str]]:
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r}; one of {SPLITS}")
    sc = split_config()
    return [r for r in rows if split_of(r["SEQN"], sc["salt"], sc["ratios"]) == split]


def eval_sample(rows: list[dict[str, str]], n: int, recipe: dict, split: str = "test") -> list[dict[str, str]]:
    """The seeded, stratified sample (recipe seed + strata) drawn from one split only. Strata extremes are the
    split's own minimum and maximum, never the whole file's."""
    from accum.ingest.structured.nhanes import sample_rows

    pool = rows_in_split(rows, split)
    if n > len(pool):
        raise ValueError(f"asked for {n} adults from split {split!r}, which has {len(pool)}")
    return sample_rows(pool, n, recipe["seed"], recipe.get("strata"))


def assignment(rows: list[dict[str, str]]) -> dict[str, str]:
    sc = split_config()
    return {str(int(float(r["SEQN"]))): split_of(r["SEQN"], sc["salt"], sc["ratios"]) for r in rows}


def read_assignment(path: str | Path | None = None) -> dict[str, str]:
    p = config.resolve_path(path or split_config()["file"])
    with open(p, newline="") as fh:
        return {r["SEQN"]: r["split"] for r in csv.DictReader(fh)}


def write_assignment(assign: dict[str, str], path: str | Path | None = None) -> Path:
    p = config.resolve_path(path or split_config()["file"])
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["SEQN", "split"])
        for seqn in sorted(assign, key=int):
            w.writerow([seqn, assign[seqn]])
    return p
