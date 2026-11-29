"""P2-1: configuration loader and dynamic vocabulary (CF1-CF5)."""
from __future__ import annotations

import pytest

from act.config_loader import ConfigError, load_config
from tests.part2.conftest import VARS_FIX
from tests.part2.helpers import copy_config, copy_rules

pytestmark = pytest.mark.unit

# Rows in the rules team's format: rule_table.csv (11 columns) + action_vocab.csv (rule_id, action_types, tests).
NEW_RULE = 'NEW_SIXTY,any,ldl >= 250,"text d","text p",routine,{days},Test fixture,n/a,,true\n'
NEW_VOCAB = "NEW_SIXTY,{at},ldl\n"


def add_rule(rules, days: int, at: str) -> None:
    with open(rules / "rule_table.csv", "a") as f:
        f.write(NEW_RULE.format(days=days))
    with open(rules / "action_vocab.csv", "a") as f:
        f.write(NEW_VOCAB.format(at=at))


def test_cf1_new_retest_days_value_appears_in_enum_and_draft_schema(tmp_path):
    rules = copy_rules(tmp_path)
    add_rule(rules, 60, "repeat_test")
    cfg = load_config(rules_dir=rules, variables_path=VARS_FIX)
    assert 60 in cfg.RETEST_DAYS
    enum = cfg.draft_schema["properties"]["actions"]["items"]["properties"]["retest_days"]["enum"]
    assert 60 in enum
    assert 60 not in load_config(rules_dir=copy_rules(tmp_path / "b"), variables_path=VARS_FIX).RETEST_DAYS


def test_cf2_unknown_lens_block_fails_with_clear_message(tmp_path):
    cdir = copy_config(tmp_path)
    p = cdir / "doctors" / "coach.yaml"
    p.write_text(p.read_text().replace("lens: [core,", "lens: [core, crystal_ball,"))
    with pytest.raises(ConfigError, match="coach.*unknown lens block 'crystal_ball'"):
        load_config(cdir)


def test_cf3_unmapped_action_type_gets_unknown_family_and_one_queue_entry(tmp_path):
    rules = copy_rules(tmp_path)
    add_rule(rules, 84, "tele_consult")
    cfg = load_config(rules_dir=rules, variables_path=VARS_FIX)
    assert cfg.family("tele_consult") == "unknown"
    q = [e for e in cfg.vocab_queue if e["value"] == "tele_consult"]
    assert len(q) == 1 and q[0]["kind"] == "action_type"
    assert "tele_consult" in cfg.ACTION_TYPES


def test_cf4_unmapped_variable_warning_names_alt_high(p2cfg):
    assert any("UNMAPPED_TEST" in w and "alt_high" in w and "can never fire" in w for w in p2cfg.warnings)
    assert not any("ALT_RECHECK_TEST" in w for w in p2cfg.warnings)
    assert p2cfg.rule_variables["UNMAPPED_TEST"] == {"alt_high"}  # collected by the rules team's names_in


@pytest.mark.parametrize("rel", ["doctors/coach.yaml", "cards/environment/env-lyme-northeast.yaml", "prompts/critic.md",
                                 "biovariation.csv", "seats.yaml", "vocab/banned_phrases.txt", "variables.yaml"])
def test_cf5_config_versions_change_with_one_byte(tmp_path, rel):
    cdir = copy_config(tmp_path)
    before = load_config(cdir).config_versions
    p = cdir / rel
    p.write_bytes(p.read_bytes() + b"\n")
    after = load_config(cdir).config_versions
    assert before != after
