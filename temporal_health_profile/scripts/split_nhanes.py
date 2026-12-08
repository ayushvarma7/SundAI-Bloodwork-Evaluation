"""Write (or check) the fixed NHANES train / valid / test split (ADR P2-014).

    .venv/bin/python scripts/split_nhanes.py            # write config/splits/nhanes_2017_2020.csv + .manifest.json
    .venv/bin/python scripts/split_nhanes.py --check    # exit 1 if the committed split does not match the data

The split is a pure function of SEQN (accum.ingest.structured.nhanes_split), so rerunning gives the same file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from accum import config  # noqa: E402
from accum.ingest.structured.nhanes import _blank, read_csv  # noqa: E402
from accum.ingest.structured.nhanes_split import (SPLITS, assignment, read_assignment, split_config,  # noqa: E402
                                                  write_assignment)


def _f(r, col):
    v = r.get(col)
    return None if _blank(v) else float(v)


def balance(rows: list[dict], assign: dict[str, str]) -> dict:
    """Per split: size, mean age, % female, % HbA1c >= 6.5 %, % HbA1c missing, mean LDL. Shows the hash split is
    balanced without being stratified on anything."""
    out = {}
    for s in SPLITS:
        rs = [r for r in rows if assign[str(int(float(r["SEQN"])))] == s]
        ages = [a for a in (_f(r, "RIDAGEYR") for r in rs) if a is not None]
        a1c = [_f(r, "LBXGH") for r in rs]
        ldl = [x for x in (_f(r, "LBDLDL") for r in rs) if x is not None]
        out[s] = {"n": len(rs),
                  "share": round(len(rs) / len(rows), 4),
                  "age_mean": round(statistics.mean(ages), 2),
                  "female_pct": round(100 * sum(_f(r, "RIAGENDR") == 2.0 for r in rs) / len(rs), 2),
                  "hba1c_ge_6_5_pct": round(100 * sum(x is not None and x >= 6.5 for x in a1c) / len(rs), 2),
                  "hba1c_missing_pct": round(100 * sum(x is None for x in a1c) / len(rs), 2),
                  "ldl_mean": round(statistics.mean(ldl), 2)}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="verify the committed split instead of writing it")
    args = ap.parse_args(argv)
    csv_path = config.resolve_path(config.get("nhanes.csv"))
    if not csv_path.exists():
        print(f"{csv_path} missing; run scripts/build_nhanes_2017_2020.py first")
        return 2
    _, rows = read_csv(csv_path)
    assign = assignment(rows)
    sc = split_config()
    split_path = config.resolve_path(sc["file"])
    if args.check:
        committed = read_assignment(split_path)
        diff = {k for k in set(assign) | set(committed) if assign.get(k) != committed.get(k)}
        print(f"{split_path.relative_to(ROOT)}: {len(committed)} committed, {len(assign)} in data, {len(diff)} differ")
        return 1 if diff else 0
    write_assignment(assign, split_path)
    manifest = {"source": str(csv_path.relative_to(ROOT)),
                "source_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
                "rows": len(rows), "salt": sc["salt"], "ratios": sc["ratios"],
                "rule": "split = bucket(sha256('<salt>|<SEQN>')[:15] / 16**15) by cumulative ratios train, valid, test",
                "usage": {"test": "the evals only (reported numbers)", "valid": "model / prompt / threshold selection",
                          "train": "pytest fixtures, demos, app, inspection"},
                "balance": balance(rows, assign)}
    mpath = split_path.with_suffix(".manifest.json")
    mpath.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"wrote {split_path.relative_to(ROOT)} and {mpath.relative_to(ROOT)}")
    for s, b in manifest["balance"].items():
        print(f"  {s:5s} " + "  ".join(f"{k}={v}" for k, v in b.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
