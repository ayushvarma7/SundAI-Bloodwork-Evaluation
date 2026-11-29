"""P2-2: variable builder and rules adapter (V1-V7)."""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest

from act.config_loader import ConfigError, load_config
from act.rules_adapter.adapter import RulesAdapter
from act.rules_adapter.urgent import raise_alerts
from act.run.record import RunStore
from tests.part2.conftest import RULES_FIX, VARS_FIX
from tests.part2.helpers import add_facts, copy_rules, draw, snapshot

pytestmark = pytest.mark.unit
AT = datetime(2026, 11, 1, tzinfo=timezone.utc)


def fired_ids(cfg, snap):
    return {f.rule["rule_id"] for f in RulesAdapter(cfg).run(snap).fired}


def test_v1_fpg_converted_from_canonical_mmol_and_dm_range_both_fires(mem_ctx, p2cfg):
    add_facts(mem_ctx, "P-V1", [draw("d", "2026-10-02", [
        {"concept": "c.glucose", "value": 7.2, "unit": "mmol/L", "attributes": {"fasting": True}},
        {"concept": "c.hba1c", "value": 6.8, "unit": "%"}])])
    snap = snapshot(mem_ctx, p2cfg, "P-V1", AT)
    assert abs(snap.variables["fpg"].value - 129.7) <= 0.5
    assert snap.variables["fpg"].unit == "mg/dL"
    assert abs(snap.variables["hba1c"].value - 6.8) < 0.01
    assert "DM_RANGE_BOTH" in fired_ids(p2cfg, snap)


def test_v2_same_draw_semantics(mem_ctx, p2cfg):
    add_facts(mem_ctx, "P-V2", [
        draw("old", "2026-03-05", [{"concept": "c.glucose", "value": 140, "unit": "mg/dL", "attributes": {"fasting": True}}]),
        draw("new", "2026-10-02", [{"concept": "c.hba1c", "value": 6.8, "unit": "%"}])])
    snap = snapshot(mem_ctx, p2cfg, "P-V2", AT)
    assert snap.variables["fpg"].value is None
    ids = fired_ids(p2cfg, snap)
    assert "DM_RANGE_A1C" in ids and "DM_RANGE_BOTH" not in ids


def test_v3_value_outside_window_is_missing(mem_ctx, p2cfg):
    add_facts(mem_ctx, "P-V3", [draw("old", "2025-09-01", [{"concept": "c.ldl_c", "value": 200, "unit": "mg/dL"}])])
    snap = snapshot(mem_ctx, p2cfg, "P-V3", AT)  # 426 days later; window 365
    assert snap.variables["ldl"].value is None
    assert "LIPID_HIGH_TEST" not in fired_ids(p2cfg, snap)
    snap2 = snapshot(mem_ctx, p2cfg, "P-V3", datetime(2026, 6, 1, tzinfo=timezone.utc))
    assert "LIPID_HIGH_TEST" in fired_ids(p2cfg, snap2)


def test_v4_inputs_only_referenced_variables_with_real_fact_ids(mem_ctx, p2cfg):
    add_facts(mem_ctx, "P-V4", [draw("d", "2026-10-02", [
        {"concept": "c.glucose", "value": 7.2, "unit": "mmol/L", "attributes": {"fasting": True}},
        {"concept": "c.hba1c", "value": 6.8, "unit": "%"}, {"concept": "c.ldl_c", "value": 200, "unit": "mg/dL"},
        {"concept": "c.alt", "value": 30, "unit": "U/L"}])])
    snap = snapshot(mem_ctx, p2cfg, "P-V4", AT)
    held = {f.fact_id for f in mem_ctx.factstore.versions("P-V4")}
    res = RulesAdapter(p2cfg).run(snap)
    assert res.fired
    for fr in res.fired:
        referenced = set(re.findall(r"[a-z_][a-z0-9_]*", fr.rule["trigger_expr"])) - {"and", "or", "not", "missing", "true", "false"}
        assert set(fr.inputs) == referenced
        for v in fr.inputs.values():
            assert v.fact_ids and set(v.fact_ids) <= held


def test_v5_urgent_alert_written_and_idempotent(mem_ctx, p2cfg, tmp_path):
    add_facts(mem_ctx, "P-V5", [draw("d", "2026-10-30", [
        {"concept": "c.glucose", "value": 450, "unit": "mg/dL", "attributes": {"fasting": False}}])])
    snap = snapshot(mem_ctx, p2cfg, "P-V5", AT)
    res = RulesAdapter(p2cfg).run(snap)
    urgent = [f for f in res.fired if f.urgent]
    assert [f.rule["rule_id"] for f in urgent] == ["GLY_URGENT_TEST"]
    store = RunStore(tmp_path / "runs.sqlite")
    assert raise_alerts(store, res.fired, "P-V5") == ["GLY_URGENT_TEST"]
    assert raise_alerts(store, res.fired, "P-V5") == []
    assert len(store.alerts("P-V5")) == 1


def test_v5_alert_row_before_llm_track_starts(mem_ctx, p2cfg, tmp_path):
    """V5 timestamps: in a full run (fake model), the alert row is older than the LLM-track marker and every LLM
    call. (Idempotency per (rule_id, snapshot_id) is test_v5_urgent_alert_written_and_idempotent.)"""
    from act.llm.fake import FakeLLM
    from act.pipeline import Pipeline

    add_facts(mem_ctx, "P-V5B", [draw("d", "2026-10-30", [
        {"concept": "c.glucose", "value": 450, "unit": "mg/dL", "attributes": {"fasting": False}}])])
    pipe = Pipeline(mem_ctx, p2cfg, FakeLLM(), workdir=tmp_path / "p2", write_back=False)
    out = pipe.run("P-V5B", valid_at=AT, known_at=AT)
    assert out.alerts == ["GLY_URGENT_TEST"]
    alerts = pipe.store.alerts("P-V5B")
    assert len(alerts) == 1
    marks = pipe.store.markers(out.run_id)
    assert alerts[0]["at_ns"] < marks["llm_track_start"]
    calls = pipe.store.calls(out.run_id)
    assert calls and all(alerts[0]["at_ns"] < c["at_ns"] for c in calls)


def test_v5_real_rules_urgent_rule_fires_through_adapter(mem_ctx):
    """Production binding (the rules team's table): random glucose 450 mg/dL fires their urgent GLY_SAFETY."""
    cfg = load_config(variables_path=VARS_FIX)
    add_facts(mem_ctx, "P-V5R", [draw("d", "2026-10-30", [
        {"concept": "c.glucose", "value": 450, "unit": "mg/dL", "attributes": {"fasting": False}}])])
    snap = snapshot(mem_ctx, cfg, "P-V5R", AT)
    res = RulesAdapter(cfg).run(snap)
    assert [f.rule["rule_id"] for f in res.fired if f.urgent] == ["GLY_SAFETY"]
    gly = next(f for f in res.fired if f.rule["rule_id"] == "GLY_SAFETY")
    assert gly.inputs["rpg"].value == 450 and gly.unmapped_variables == []
    for f in res.fired:  # nothing that needs an unmapped variable is ever reported as fired
        assert not (cfg.rule_variables[f.rule["rule_id"]] - set(cfg.variables))


def test_v6_sensitive_variable_in_inputs_never_in_prompts(mem_ctx, tmp_path):
    from act.llm_track.prompts import build_doctor_prompt
    from tests.part2.helpers import view_of

    rules = copy_rules(tmp_path)
    with open(rules / "rule_table.csv", "a") as f:
        f.write('ASIAN_A1C_TEST,A,asian == true and hba1c >= 5.7,"d text","p text",routine,365,Test fixture,n/a,,true\n')
    with open(rules / "action_vocab.csv", "a") as f:
        f.write("ASIAN_A1C_TEST,repeat_test,hba1c\n")
    cfg = load_config(rules_dir=rules, variables_path=VARS_FIX)
    add_facts(mem_ctx, "P-V6", [
        draw("demo", "2026-01-01", [{"concept": "c.race_ethnicity", "kind": "demographic", "value": "Non-Hispanic Asian"},
                                    {"concept": "c.sex", "kind": "demographic", "value": "female"}], doc_type="clinic_note"),
        draw("d", "2026-10-02", [{"concept": "c.hba1c", "value": 5.9, "unit": "%"}])])
    snap = snapshot(mem_ctx, cfg, "P-V6", AT)
    fr = next(f for f in RulesAdapter(cfg).run(snap).fired if f.rule["rule_id"] == "ASIAN_A1C_TEST")
    assert fr.inputs["asian"].value is True and fr.inputs["asian"].sensitive
    view, _ = view_of(cfg, snap)
    terms = [t.lower() for t in cfg.sensitive["values"]] + ["asian"]
    for persona in cfg.doctors.values():
        p = build_doctor_prompt(persona, view)
        text = (p.system + "\n".join(p.blocks)).lower()
        for t in terms:
            assert not re.search(rf"\b{re.escape(t)}\b", text), (persona.doctor_id, t)


def test_v7_every_variable_unit_has_a_conversion_path(tmp_path):
    load_config(rules_dir=RULES_FIX, variables_path=VARS_FIX)  # the shipped table loads
    bad = tmp_path / "variables.yaml"
    bad.write_text(VARS_FIX.read_text().replace('ldl:    {concept: c.ldl_c,   unit: "mg/dL"', 'ldl:    {concept: c.ldl_c,   unit: "mg/g"'))
    with pytest.raises(ConfigError, match="no conversion path c.ldl_c"):
        load_config(rules_dir=RULES_FIX, variables_path=bad)
