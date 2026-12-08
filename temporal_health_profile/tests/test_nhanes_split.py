"""NHANES train / valid / test split (ADR P2-014, VibeCoded PR-004)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from accum import config
from accum.ingest.structured.nhanes import _blank, read_csv
from accum.ingest.structured.nhanes_split import (DEFAULT_RATIOS, SPLITS, assignment, eval_sample, read_assignment,
                                                  rows_in_split, split_config, split_of)

ROOT = Path(__file__).resolve().parents[1]
RECIPE = yaml.safe_load((ROOT / "tests/fixtures/nhanes_sample_recipe.yaml").read_text())


@pytest.fixture(scope="module")
def rows():
    path = config.resolve_path(config.get("nhanes.csv"))
    if not path.exists():
        pytest.skip("NHANES CSV missing; run scripts/build_nhanes_2017_2020.py")
    return read_csv(path)[1]


@pytest.mark.unit
def test_split_is_a_pure_function_of_seqn():
    sc = split_config()
    assert split_of("109679") == split_of("109679.0") == split_of("109679", sc["salt"], sc["ratios"])
    # the salt matters: another salt reshuffles (so the split is a choice we record, not an accident)
    many = [str(100000 + i) for i in range(2000)]
    assert [split_of(s) for s in many] != [split_of(s, "other-salt", sc["ratios"]) for s in many]


@pytest.mark.unit
def test_config_ratios_are_70_15_15():
    assert split_config()["ratios"] == DEFAULT_RATIOS == {"train": 0.70, "valid": 0.15, "test": 0.15}


@pytest.mark.unit
def test_splits_are_disjoint_cover_everyone_and_match_the_ratios(rows):
    parts = {s: {r["SEQN"] for r in rows_in_split(rows, s)} for s in SPLITS}
    assert not (parts["train"] & parts["valid"]) and not (parts["train"] & parts["test"]) \
        and not (parts["valid"] & parts["test"])
    assert set().union(*parts.values()) == {r["SEQN"] for r in rows}
    for s, want in DEFAULT_RATIOS.items():
        assert abs(len(parts[s]) / len(rows) - want) < 0.015, (s, len(parts[s]))


@pytest.mark.unit
def test_committed_assignment_matches_the_data(rows):
    """config/splits/nhanes_2017_2020.csv is the reviewable record; it must equal the recomputed split."""
    assert read_assignment() == assignment(rows)


@pytest.mark.unit
def test_eval_sample_comes_only_from_test_and_uses_the_splits_own_extremes(rows):
    test_ids = {r["SEQN"] for r in rows_in_split(rows, "test")}
    sample = eval_sample(rows, 50, RECIPE, "test")
    assert len(sample) == 50 and {r["SEQN"] for r in sample} <= test_ids
    pool = rows_in_split(rows, "test")
    a1c = [float(r["LBXGH"]) for r in pool if not _blank(r.get("LBXGH"))]
    got = [float(r["LBXGH"]) for r in sample if not _blank(r.get("LBXGH"))]
    assert min(a1c) in got and max(a1c) in got          # strata extremes: the test split's, not the file's
    assert eval_sample(rows, 50, RECIPE, "test") == sample                            # seeded
    assert {r["SEQN"] for r in eval_sample(rows, 50, RECIPE, "valid")}.isdisjoint(test_ids)


@pytest.mark.unit
def test_pytest_fixture_sample_comes_only_from_train(rows):
    from tests.nhanes_helpers import load_sample

    train_ids = {r["SEQN"] for r in rows_in_split(rows, "train")}
    _, sample = load_sample(40)
    assert {r["SEQN"] for r in sample} <= train_ids


@pytest.mark.unit
@pytest.mark.parametrize("script", ["eval/run_eval.py", "eval/part2/run_eval.py"])
def test_evals_sample_nhanes_only_through_the_split(script):
    """No eval may bypass the split by calling sample_rows on the whole file, and both default to `test`."""
    src = (ROOT / script).read_text()
    assert not re.search(r"\bsample_rows\(", src), f"{script} samples NHANES without the split"
    assert "eval_sample(" in src
    assert re.search(r'"--nhanes-split", choices=\["test", "valid"\], default="test"', src)
