"""Load the project datasets into the case store.

    nhanes     data/processed/nhanes_dm.parquet   REAL, one visit per adult (NHANES 2017-March 2020)
    synthetic  data/synthetic/patients.json       FICTIONAL multi-visit trajectories (see data/synthetic/README.md)

Runs automatically on backend startup (AUTO_IMPORT_DATA=true). A dataset is re-imported only
when its file changes (sha256 recorded in storage/imports.json). Manual:
    uv run python -m app.data.datasets [--force]
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import sys
import time
from pathlib import Path

import pandas as pd

from .. import storage
from ..cases.ingest import ingest_any
from ..config import settings
from ..models import now

log = logging.getLogger("datasets")

RACE = {1: "mexican_american", 2: "other_hispanic", 3: "nh_white", 4: "nh_black", 6: "nh_asian", 7: "other"}
# parquet column -> canonical lab name (contracts/README.md)
NHANES_LABS = {
    "hba1c_pct": ("hba1c", "%"),
    "glucose_fasting_mg_dl": ("fasting_glucose", "mg/dL"),      # only kept when the participant fasted
    "glucose_serum_mg_dl": ("random_glucose", "mg/dL"),         # non-fasting serum glucose (safety rule only)
    "ldl_friedewald_mg_dl": ("ldl_c", "mg/dL"),
    "hdl_mg_dl": ("hdl_c", "mg/dL"),
    "triglycerides_mg_dl": ("triglycerides", "mg/dL"),
    "total_chol_mg_dl": ("total_cholesterol", "mg/dL"),
    "urine_alb_creat_mg_g": ("uacr", "mg/g"),
    "creatinine_mg_dl": ("creatinine", "mg/dL"),
    "insulin_uu_ml": ("fasting_insulin", "uU/mL"),              # fasting subsample only
    "hscrp_mg_l": ("hs_crp", "mg/L"),
    "alt_u_l": ("alt", "U/L"),
    "ast_u_l": ("ast", "U/L"),
    "platelets_k_ul": ("platelets", "10^3/uL"),
    "hemoglobin_g_dl": ("hemoglobin", "g/dL"),
}
FASTING_ONLY = {"glucose_fasting_mg_dl", "insulin_uu_ml"}
# What the participant reports being told / prescribed: kept as the "usual care" record
USUAL_CARE = ["told_prediabetes", "told_control_weight", "told_increase_exercise", "told_reduce_salt",
              "told_reduce_fat_calories", "told_high_bp", "told_take_bp_meds", "told_high_chol",
              "told_take_chol_meds", "taking_chol_meds", "taking_insulin", "taking_diabetes_pills",
              "rx_metformin", "rx_statin", "rx_insulin"]


def _num(v) -> float | None:
    return None if v is None or pd.isna(v) else float(v)


def nhanes_records(path: Path = settings.nhanes_file) -> list[dict]:
    df = pd.read_parquet(path)
    records = []
    for r in df.to_dict(orient="records"):
        fasted = (_num(r.get("wt_fasting")) or 0) > 0
        labs = []
        for col, (name, unit) in NHANES_LABS.items():
            v = _num(r.get(col))
            if v is None or (col in FASTING_ONLY and not fasted):
                continue
            labs.append({"name": name, "value": round(v, 2), "unit": unit})
        if not labs:
            continue
        meds = [m.strip() for m in str(r.get("rx_drugs") or "").split(";")
                if m.strip() and m.strip() not in {"99999", "77777", "nan", "None"}]
        on_dm_meds = any(_num(r.get(k)) == 1 for k in ("rx_metformin", "rx_insulin", "taking_insulin",
                                                         "taking_diabetes_pills"))
        has_dm = _num(r.get("told_diabetes")) == 1 or on_dm_meds
        a1c = _num(r.get("hba1c_pct"))
        records.append({
            "case_id": f"nhanes-{int(r['SEQN'])}",
            "label": f"NHANES {int(r['SEQN'])} · {int(r['age'])}{r['sex']}"
                     + (f" · A1c {a1c:g}" if a1c is not None else "") + (" · known DM" if has_dm else ""),
            "patient": {"age": int(r["age"]), "sex": r["sex"],
                        "race_ethnicity": RACE.get(int(r["race_eth"]) if _num(r.get("race_eth")) else -1),
                        "has_diabetes": bool(has_dm), "medications": meds},
            "labs": labs,
            "notes": "REAL NHANES 2017-March 2020 participant, single visit (exam date not public: "
                     "due dates count from today).",
            "dataset": "nhanes_2017_2020",
            "seqn": int(r["SEQN"]),
            "fasted": fasted,
            "usual_care": {k: (None if _num(r.get(k)) is None else int(_num(r.get(k)))) for k in USUAL_CARE},
        })
    return records


def synthetic_records(path: Path = settings.synthetic_file) -> list[dict]:
    return [{**r, "source": f"synthetic:{r['series_id']}"} for r in json.loads(path.read_text())["cases"]]


DATASETS = {"nhanes": (lambda: settings.nhanes_file, nhanes_records),
            "synthetic": (lambda: settings.synthetic_file, synthetic_records)}


def _fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _marker_path():
    return storage.path("imports.json")


async def import_datasets(force: bool = False) -> dict:
    """Import every dataset whose file changed since the last import. Returns the marker."""
    marker = storage.read_json(_marker_path()) or {}
    for name, (path_fn, loader) in DATASETS.items():
        path = path_fn()
        if not path.exists():
            log.warning("dataset %s missing at %s; skipped", name, path)
            continue
        fp = _fingerprint(path)
        if not force and marker.get(name, {}).get("sha256") == fp:
            continue
        t = time.time()
        records = loader(path)
        cases, warnings = await ingest_any(records, replace_existing=True)
        skipped = sum(1 for w in warnings if "skipped" in w)
        marker[name] = {"file": path.name, "sha256": fp, "records": len(records), "cases": len(cases), "skipped": skipped,
                        "seconds": round(time.time() - t, 1), "imported_at": now().isoformat()}
        storage.write_json(_marker_path(), marker)
        log.info("imported %s: %d cases from %d records in %.1fs", name, len(cases), len(records),
                 time.time() - t)
    return marker


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    marker = asyncio.run(import_datasets(force="--force" in sys.argv))
    print(json.dumps(marker, indent=1))


if __name__ == "__main__":
    main()
