"""Build data/nhanes_diabetes_2017_2020.csv: one row per non-pregnant adult, NHANES 2017-March 2020 (P_ files).

Base: the starter table data/processed/nhanes_dm.parquet (lab-action-datasets build, 9,693 adults x 83).
Adds (data/README.md §4) from the nhanes-snapshot CSV mirror, merged on SEQN:
  P_DEMO  RIDEXPRG (pregnancy), SDMVPSU, SDMVSTRA, WTMECPRP, RIDRETH3
  P_BMX   BMXBMI, BMXWAIST
  P_BPXO  BPXOSY1-3, BPXODI1-3 (averaged)
  P_SMQ   SMQ020, SMQ040
  P_MCQ   MCQ300C, MCQ160C/D/E/F
  P_DIQ   DIQ010, DIQ160, DIQ291, DIQ050, DIQ070, DIQ180
Derives eGFR (CKD-EPI 2021, race-free; same function as the backend) and the lab_glycemia label.

Usage: python ml/build_nhanes_diabetes.py   (downloads to data/raw/nhanes_extra/ if missing)
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
from app.guideline.normalizer import ckd_epi_2021  # noqa: E402

BASE = REPO / "data" / "processed" / "nhanes_dm.parquet"
RAW = REPO / "data" / "raw" / "nhanes_extra"
OUT = REPO / "data" / "nhanes_diabetes_2017_2020.csv"
MIRROR = "https://raw.githubusercontent.com/deepayan/nhanes-snapshot/main/data/{}.csv.xz"
TABLES = {
    "P_DEMO": ["RIDEXPRG", "SDMVPSU", "SDMVSTRA", "WTMECPRP", "RIDRETH3"],
    "P_BMX": ["BMXBMI", "BMXWAIST"],
    "P_BPXO": ["BPXOSY1", "BPXOSY2", "BPXOSY3", "BPXODI1", "BPXODI2", "BPXODI3"],
    "P_SMQ": ["SMQ020", "SMQ040"],
    "P_MCQ": ["MCQ300C", "MCQ160C", "MCQ160D", "MCQ160E", "MCQ160F"],
    "P_DIQ": ["DIQ010", "DIQ160", "DIQ291", "DIQ050", "DIQ070", "DIQ180"],
}


def load_table(name: str) -> pd.DataFrame:
    path = RAW / f"{name}.csv.xz"
    if not path.exists():
        RAW.mkdir(parents=True, exist_ok=True)
        print(f"downloading {name} ...")
        urllib.request.urlretrieve(MIRROR.format(name), path)
    df = pd.read_csv(path)
    missing = [c for c in TABLES[name] if c not in df.columns]
    if missing:
        raise SystemExit(f"{name}: missing columns {missing}")
    return df[["SEQN", *TABLES[name]]]


def yes(s: pd.Series) -> pd.Series:
    """NHANES 1=yes, 2=no, 7/9=refused/don't know -> 1.0 / 0.0 / NaN."""
    return s.map({1: 1.0, 2: 0.0})


def build() -> pd.DataFrame:
    if not BASE.exists():
        raise SystemExit(f"missing {BASE}; build it with lab-action-datasets (see data/README.md)")
    df = pd.read_parquet(BASE)
    for name in TABLES:
        df = df.merge(load_table(name), on="SEQN", how="left")

    n0 = len(df)
    df = df[(df["age"] >= 18) & (df["RIDEXPRG"] != 1)].copy()
    print(f"adults: {n0} -> {len(df)} after excluding pregnancy (RIDEXPRG == 1)")

    sy = df[["BPXOSY1", "BPXOSY2", "BPXOSY3"]]
    di = df[["BPXODI1", "BPXODI2", "BPXODI3"]]
    out = pd.DataFrame({
        "SEQN": df["SEQN"],
        "age": df["age"],
        "sex": df["sex"],
        "race_eth": df["RIDRETH3"],
        "asian": (df["RIDRETH3"] == 6).astype(int),
        "bmi": df["BMXBMI"],
        "waist_cm": df["BMXWAIST"],
        "sbp": sy.mean(axis=1).round(1),
        "dbp": di.mean(axis=1).round(1),
        "smoker": np.where(df["SMQ040"].isin([1, 2]), 1.0,
                           np.where(df["SMQ040"].eq(3) | df["SMQ020"].eq(2), 0.0, np.nan)),
        "family_hx_diabetes": yes(df["MCQ300C"]),
        "cvd_history": df[["MCQ160C", "MCQ160D", "MCQ160E", "MCQ160F"]].apply(
            lambda r: 1.0 if (r == 1).any() else (0.0 if r.isin([2]).all() else np.nan), axis=1),
        "htn_history": df["told_high_bp"],
        "on_statin": ((df["taking_chol_meds"] == 1) | (df["rx_statin"] == 1)).astype(int),
        # labs (NHANES var in comment)
        "LBXGH": df["hba1c_pct"],                       # HbA1c %
        "LBXGLU": df["glucose_fasting_mg_dl"].where(df["wt_fasting"] > 0),  # fasting glucose, valid fasting weight only
        "ldl_c": df["ldl_friedewald_mg_dl"],
        "hdl_c": df["hdl_mg_dl"],
        "triglycerides": df["triglycerides_mg_dl"],
        "total_cholesterol": df["total_chol_mg_dl"],
        "uacr": df["urine_alb_creat_mg_g"],
        "creatinine": df["creatinine_mg_dl"],
        # questionnaire
        "DIQ010": df["DIQ010"],
        "DIQ160": df["DIQ160"],
        "DIQ291": df["DIQ291"],
        "DIQ180": df["DIQ180"],
        "has_diabetes": (df["DIQ010"] == 1).astype(int),
        "told_prediabetes": (df["DIQ160"] == 1).astype(int),
        # survey design
        "WTMECPRP": df["WTMECPRP"],
        "WTSAFPRP": df["wt_fasting"].where(df["wt_fasting"] > 0),
        "SDMVPSU": df["SDMVPSU"],
        "SDMVSTRA": df["SDMVSTRA"],
    })
    out["egfr"] = [ckd_epi_2021(c, a, s) if pd.notna(c) else np.nan
                   for c, a, s in zip(out["creatinine"], out["age"], out["sex"])]

    a1c, fpg = out["LBXGH"], out["LBXGLU"]
    dm = (a1c >= 6.5) | (fpg >= 126)
    pre = ((a1c >= 5.7) & (a1c < 6.5)) | ((fpg >= 100) & (fpg < 126))
    has_lab = a1c.notna() | fpg.notna()
    out["lab_glycemia"] = np.select([~has_lab, dm, pre], [None, "diabetes_range", "prediabetes_range"], "normal")
    out["lab_dysglycemia"] = np.where(has_lab, (dm | pre).astype(float), np.nan)

    assert not out["WTMECPRP"].isna().any(), "every examined adult needs WTMECPRP"
    return out


if __name__ == "__main__":
    df = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False)
    print(f"wrote {OUT.relative_to(REPO)}: {df.shape[0]} rows x {df.shape[1]} cols")
    print(df["lab_glycemia"].value_counts(dropna=False).to_string())
    print("non-null:", {c: int(df[c].notna().sum()) for c in ["bmi", "waist_cm", "sbp", "smoker", "family_hx_diabetes", "cvd_history", "DIQ291"]})
