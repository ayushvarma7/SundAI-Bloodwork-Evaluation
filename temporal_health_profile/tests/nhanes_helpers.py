"""Shared NHANES test helpers (sample recipe, round-trip comparison)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from accum import config
from accum.ingest.structured.nhanes import NhanesMapper, _blank, _code, read_csv, sample_rows
from accum.ingest.structured.nhanes_split import rows_in_split

RECIPE = Path(__file__).parent / "fixtures" / "nhanes_sample_recipe.yaml"


def recipe() -> dict:
    return yaml.safe_load(RECIPE.read_text())


def load_sample(n: int | None = None, seed: int | None = None) -> tuple[list[str], list[dict[str, str]]]:
    r = recipe()
    path = config.resolve_path(r["csv"])
    if not path.exists():
        pytest.skip(f"{path} missing; run `python scripts/build_nhanes_2017_2020.py`")
    header, rows = read_csv(path)
    rows = rows_in_split(rows, "train")   # tests build and debug on train only; test is the evals' (ADR P2-014)
    return header, sample_rows(rows, n or r["size"], seed if seed is not None else r["seed"], r["strata"])


def compare_row(mapper: NhanesMapper, row: dict[str, str], rebuilt: dict) -> list[str]:
    """Return a list of mismatches between a CSV row and its reconstruction (empty = lossless)."""
    problems = []
    for col, spec in mapper.cols.items():
        if spec.get("ignore") or spec.get("role") in ("patient_id", "row_attribute", "survey_meta"):
            continue
        raw = row.get(col, "")
        if _blank(raw):
            if col in rebuilt and rebuilt[col] not in (None, [], ""):
                problems.append(f"{col}: empty in CSV but rebuilt {rebuilt[col]!r}")
            continue
        if col not in rebuilt:
            problems.append(f"{col}: {raw!r} missing after round trip")
            continue
        got = rebuilt[col]
        if spec.get("format") == "rx_json_list":
            want = sorted({i["drug"] for i in json.loads(raw)})
            if want != got:
                problems.append(f"{col}: {want} != {got}")
        elif "codes" in spec or spec.get("answer"):
            if _code(raw) != _code(str(got)):
                problems.append(f"{col}: code {raw!r} != {got!r}")
        else:
            want = float(raw)
            if abs(want - float(got)) > 0.01 * max(abs(want), 1e-9) and not (want == 0 and abs(float(got)) < 1e-9):
                problems.append(f"{col}: {want} != {got}")
    return problems
