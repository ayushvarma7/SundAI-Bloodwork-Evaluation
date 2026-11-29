"""P2-0: the contract with the rules track (X1-X4), against the rules team's REAL loader and engine
(backend/app/guideline, reached through act.rules_track_shim; ADR P2-001)."""
from __future__ import annotations

import json
import shutil

import jsonschema
import pytest

from act import rules_track_shim as shim
from act.config_loader import CONFIG_DIR, PROJECT_ROOT, load_binding, load_config
from tests.part2.conftest import RULES_FIX, protected_paths, tree_hash

pytestmark = pytest.mark.unit
REAL_RULES = (PROJECT_ROOT / ".." / "rules").resolve()
REAL_GUIDELINE = (PROJECT_ROOT / ".." / "backend" / "app" / "guideline").resolve()


@pytest.fixture()
def binding():
    return load_binding(CONFIG_DIR)


def test_binding_points_at_the_real_rules_track(binding):
    from backend.app.guideline import engine, rules, safe_expr

    assert binding.rules_dir.resolve() == REAL_RULES
    assert {p.resolve() for p in binding.protected_paths} == {REAL_RULES, REAL_GUIDELINE}
    assert binding.check_error is safe_expr.ExprError
    assert shim._rules is rules and shim._engine is engine and shim._safe_expr is safe_expr


def test_x1_fixture_rules_load_through_rules_loader_and_validate(binding):
    from backend.app.guideline.rules import Rule

    rules = binding.load(RULES_FIX)
    schema = json.loads((RULES_FIX / "rule.schema.json").read_text())
    ids = [r.rule_id for r in rules]
    assert ids == ["DM_RANGE_BOTH", "DM_RANGE_A1C", "GLY_URGENT_TEST", "LIPID_HIGH_TEST", "ALT_RECHECK_TEST", "UNMAPPED_TEST"]
    for r in rules:
        assert isinstance(r, Rule)  # their dataclass, not a Part 2 copy
        jsonschema.validate(r.to_dict(), schema)
    dm = next(r for r in rules if r.rule_id == "DM_RANGE_BOTH").to_dict()
    assert dm["tests"] == ["hba1c", "fasting_glucose", "*"] and dm["action_types"] == ["diagnostic_visit", "repeat_test"]
    assert dm["citations"] == [{"source": "ADA Standards of Care 2026", "section": "§2", "evidence_grade": None,
                                "url": "https://diabetesjournals.org/care/issue/49/Supplement_1"}]
    by = {r.rule_id: r.to_dict() for r in rules}
    assert (by["GLY_URGENT_TEST"]["priority"], by["GLY_URGENT_TEST"]["retest_days"]) == ("urgent", 7)
    assert (by["LIPID_HIGH_TEST"]["priority"], by["LIPID_HIGH_TEST"]["retest_days"]) == ("high", 84)
    assert (by["ALT_RECHECK_TEST"]["priority"], by["ALT_RECHECK_TEST"]["retest_days"]) == ("moderate", 14)
    assert by["UNMAPPED_TEST"]["trigger_expr"] == "alt_high == true"


def test_x1_loader_does_not_leak_rules_dir_into_their_module(binding):
    from backend.app.guideline import rules as their_rules

    before = their_rules.RULES_DIR
    binding.load(RULES_FIX)
    assert their_rules.RULES_DIR == before
    assert [r.rule_id for r in their_rules.load_rules()] == [r.rule_id for r in binding.load(before)]


def test_x2_duplicate_rule_id_fails_in_their_loader(binding, tmp_path):
    d = tmp_path / "rules"
    shutil.copytree(RULES_FIX, d)
    lines = (d / "rule_table.csv").read_text().splitlines()
    (d / "rule_table.csv").write_text("\n".join(lines + [lines[1]]) + "\n")
    with pytest.raises(ValueError, match="duplicate rule_id DM_RANGE_BOTH") as ei:
        binding.load(d)
    assert ei.traceback[-1].path.name == "rules.py" and "guideline" in str(ei.traceback[-1].path)


def test_x3_evaluation_entry_point_fires_dm_range_both(binding):
    rules = binding.load(RULES_FIX)
    fired = {r.rule_id for r in binding.evaluate(rules, {"hba1c": 6.8, "fpg": 130})}
    assert "DM_RANGE_BOTH" in fired
    fired = {r.rule_id for r in binding.evaluate(rules, {"hba1c": 6.4, "fpg": 130})}
    assert "DM_RANGE_BOTH" not in fired


def test_x3_evaluation_goes_through_their_engine(binding, monkeypatch):
    from backend.app.guideline import engine

    calls = []
    real = engine.evaluate_rules

    def spy(env):
        calls.append(dict(env))
        return real(env)

    monkeypatch.setattr(engine, "evaluate_rules", spy)
    rules = binding.load(RULES_FIX)
    assert [r.rule_id for r in binding.evaluate(rules, {"hba1c": 6.8, "fpg": 130})] == ["DM_RANGE_BOTH"]
    assert len(calls) == 1 and calls[0]["pathway"] == "A"
    assert {"hba1c", "fpg", "rpg", "ldl", "alt", "alt_high"} <= calls[0].keys()  # full env, None-defaulted


def test_x3_pathway_set_from_has_diabetes(binding):
    rules = binding.load(RULES_FIX)
    v = {"hba1c": 6.8, "fpg": 130, "alt": 75}
    assert {r.rule_id for r in binding.evaluate(rules, {**v, "has_diabetes": False})} == {"DM_RANGE_BOTH", "ALT_RECHECK_TEST"}
    # pathway B (known diabetes): the A-only diagnostic rule is skipped by their engine; `any` rules still fire
    assert {r.rule_id for r in binding.evaluate(rules, {**v, "has_diabetes": True})} == {"ALT_RECHECK_TEST"}


def test_x3_rule_with_unmapped_variable_never_fires(binding):
    rules = binding.load(RULES_FIX)
    # alt_high is not among the variables (unmapped); `alt_high == true` cannot hold anyway, but a negation could:
    assert "UNMAPPED_TEST" not in {r.rule_id for r in binding.evaluate(rules, {"hba1c": 5.0})}
    assert "UNMAPPED_TEST" in {r.rule_id for r in binding.evaluate(rules, {"alt_high": True})}  # mapped -> fires


def test_x3_negation_on_unmapped_variable_is_not_reported(binding):
    """With the real production table: DM_STATIN_START is `40 <= age <= 75 and not on_statin and not cvd_history`.
    Their engine would fire it on None-defaults; on_statin/cvd_history are unmapped in Part 2, so it must not."""
    rules = binding.load(binding.rules_dir)
    v = {"age": 50, "has_diabetes": True}
    assert "DM_STATIN_START" not in {r.rule_id for r in binding.evaluate(rules, v)}
    assert "DM_STATIN_START" in {r.rule_id for r in binding.evaluate(rules, {**v, "on_statin": False, "cvd_history": False})}


def test_x3_check_is_their_names_in_and_raises_their_error(binding):
    assert binding.check("hba1c >= 6.5 and missing(fpg)") == {"hba1c", "fpg"}
    with pytest.raises(binding.check_error):
        binding.check("__import__('os').system('true')")
    with pytest.raises(binding.check_error):
        binding.check("hba1c >=")


def test_production_config_loads_with_the_real_rules():
    cfg = load_config()
    ids = {r["rule_id"] for r in cfg.rules}
    assert {"GLY_SAFETY", "DM_RANGE_BOTH", "DM_RANGE_A1C", "LDL_SEVERE"} <= ids
    assert next(r for r in cfg.rules if r["rule_id"] == "GLY_SAFETY")["priority"] == "urgent"
    # unmapped composite / context variables are reported, never silently evaluated
    assert any("DM_STATIN_START" in w and "on_statin" in w and "can never fire" in w for w in cfg.warnings)


def test_x4_tree_hash_detects_changes(tmp_path):
    p = tmp_path / "rules"
    p.mkdir()
    (p / "a.csv").write_text("x")
    before = tree_hash([p])
    (p / "a.csv").write_text("y")
    assert tree_hash([p]) != before


def test_x4_protected_paths_unchanged_so_far(protected_start):
    """The session-level check (tests/conftest.py pytest_sessionfinish) repeats this after the whole suite."""
    assert protected_start, "protected paths were not hashed at session start"
    keys = {str(p) for p in protected_start}
    assert any(k.endswith("rule_table.csv") for k in keys) and any(k.endswith("engine.py") for k in keys)
    assert tree_hash(protected_paths()) == protected_start
