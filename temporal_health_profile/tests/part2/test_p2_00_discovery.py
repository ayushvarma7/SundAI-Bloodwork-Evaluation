"""P2-0: the contract with the rules track (X1-X4). The rules track is the stand-in (ADR P2-001)."""
from __future__ import annotations

import json
import shutil

import jsonschema
import pytest

from act.config_loader import CONFIG_DIR, load_binding
from tests.part2.conftest import RULES_FIX, protected_paths, tree_hash

pytestmark = pytest.mark.unit


@pytest.fixture()
def binding():
    return load_binding(CONFIG_DIR)


def test_x1_fixture_rules_load_through_rules_loader_and_validate(binding):
    rules = binding.load(RULES_FIX)
    schema = json.loads((RULES_FIX / "rule.schema.json").read_text())
    ids = [r.rule_id for r in rules]
    assert ids == ["DM_RANGE_BOTH", "DM_RANGE_A1C", "GLY_URGENT_TEST", "LIPID_HIGH_TEST", "ALT_RECHECK_TEST", "UNMAPPED_TEST"]
    for r in rules:
        jsonschema.validate(r.to_dict(), schema)
    dm = next(r for r in rules if r.rule_id == "DM_RANGE_BOTH").to_dict()
    assert dm["tests"] == ["hba1c", "fasting_glucose", "*"] and dm["action_types"] == ["diagnostic_visit", "repeat_test"]


def test_x2_duplicate_rule_id_fails_in_their_loader(binding, tmp_path):
    d = tmp_path / "rules"
    shutil.copytree(RULES_FIX, d)
    lines = (d / "rule_table.csv").read_text().splitlines()
    (d / "rule_table.csv").write_text("\n".join(lines + [lines[1]]) + "\n")
    with pytest.raises(Exception, match="duplicate rule_id"):
        binding.load(d)


def test_x3_evaluation_entry_point_fires_dm_range_both(binding):
    rules = binding.load(RULES_FIX)
    fired = {r.rule_id for r in binding.evaluate(rules, {"hba1c": 6.8, "fpg": 130})}
    assert "DM_RANGE_BOTH" in fired
    fired = {r.rule_id for r in binding.evaluate(rules, {"hba1c": 6.4, "fpg": 130})}
    assert "DM_RANGE_BOTH" not in fired


def test_x4_tree_hash_detects_changes(tmp_path):
    p = tmp_path / "rules"
    p.mkdir()
    (p / "a.csv").write_text("x")
    before = tree_hash([p])
    (p / "a.csv").write_text("y")
    assert tree_hash([p]) != before


def test_x4_protected_paths_unchanged_so_far(protected_start):
    """The session-level check (conftest pytest_sessionfinish) repeats this after the whole suite."""
    assert protected_start, "protected paths were not hashed at session start"
    assert tree_hash(protected_paths()) == protected_start
