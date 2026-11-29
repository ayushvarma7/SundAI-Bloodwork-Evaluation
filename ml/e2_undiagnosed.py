"""E2: the undiagnosed gap. Weighted share of US adults with prediabetes- or diabetes-range labs who were
never told (DIQ160 != 1 and DIQ010 != 1). A1c analyses use WTMECPRP; fasting-glucose analyses use WTSAFPRP.
Single time-point labs: results are "lab-defined", not diagnoses.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from survey import domain_proportion

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data" / "nhanes_diabetes_2017_2020.csv"
OUT = REPO / "ml" / "results" / "e2_undiagnosed.json"


def main() -> dict:
    df = pd.read_csv(DATA)
    never_told = (df["DIQ160"] != 1) & (df["DIQ010"] != 1)
    no_dx = df["DIQ010"] != 1
    a1c, fpg = df["LBXGH"], df["LBXGLU"]

    res = {
        "definition": "never told = DIQ160 != 1 and DIQ010 != 1 (borderline DIQ010=3 counts as not told diabetes)",
        "prediabetes_a1c": {
            "domain": "A1c 5.7-6.4%, no diabetes diagnosis",
            "weight": "WTMECPRP",
            **domain_proportion(df, never_told, (a1c >= 5.7) & (a1c < 6.5) & no_dx, "WTMECPRP"),
        },
        "prediabetes_fpg": {
            "domain": "Fasting glucose 100-125 mg/dL, no diabetes diagnosis (fasting subsample)",
            "weight": "WTSAFPRP",
            **domain_proportion(df, never_told, (fpg >= 100) & (fpg < 126) & no_dx, "WTSAFPRP"),
        },
        "diabetes_range_a1c": {
            "domain": "A1c >= 6.5%, no diabetes diagnosis",
            "weight": "WTMECPRP",
            "note": "share of all adults with diabetes-range A1c who report no diabetes diagnosis",
            **domain_proportion(df, ~((df["DIQ010"] == 1)), a1c >= 6.5, "WTMECPRP"),
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=2))
    p = res["prediabetes_a1c"]
    print(f"Headline: {p['estimate']:.1%} (95% CI {p['ci95'][0]:.1%}-{p['ci95'][1]:.1%}) of US adults with "
          f"prediabetes-range A1c were never told (n={p['n_unweighted']}).")
    for k in ("prediabetes_fpg", "diabetes_range_a1c"):
        r = res[k]
        print(f"{k}: {r['estimate']:.1%} ({r['ci95'][0]:.1%}-{r['ci95'][1]:.1%}), n={r['n_unweighted']}")
    return res


if __name__ == "__main__":
    main()
