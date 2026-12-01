"""P2-6 acceptance tests (designdoc2): case card, lens blocks and prompt builder, L1-L6."""
from __future__ import annotations

import inspect
import json
import re

import pytest

from act.llm_track import seats
from act.llm_track.casecard import render_core
from act.llm_track.prompts import build_doctor_prompt

from tests.part2.helpers import add_facts, draw, scenario_snapshot, view_of

pytestmark = pytest.mark.unit


def _full_prompts(ctx, cfg, sid: str = "SYN-001", extra_draws: list[dict] | None = None):
    """Every roster doctor's prompt for the scenario at full depth (a superset of any full-depth seat filling)."""
    s, snap = scenario_snapshot(ctx, cfg, sid)
    if extra_draws:
        add_facts(ctx, s["person_id"], extra_draws)
        from tests.part2.helpers import snapshot
        snap = snapshot(ctx, cfg, s["person_id"], s["run_at"])
    view, tr = view_of(cfg, snap, depth="full")
    filled = seats.fill(cfg.seats, "full", tr.mode, tr.flags)
    assert len(filled) == len(cfg.seats["depths"]["full"])
    doctors = sorted(set(filled.values()) | set(cfg.doctors))
    return snap, view, filled, {d: build_doctor_prompt(cfg.doctors[d], view) for d in doctors}


def _text(p) -> str:
    return "\n".join([p.system, *p.blocks])


# L1 ------------------------------------------------------------------------------------------------------------
def test_l1_each_manifest_has_exactly_its_persona_blocks(mem_ctx, p2cfg):
    snap, _, filled, prompts = _full_prompts(mem_ctx, p2cfg)
    for d, p in prompts.items():
        lens = p2cfg.doctors[d].lens
        assert p.manifest["blocks"] == ["core", *[b for b in lens if b != "core"]], d
        assert set(p.manifest["blocks"]) == set(lens), d
        assert "core" in p.manifest["blocks"], d
    assert "cards:environment" in prompts["context"].manifest["blocks"]
    assert "cards:environment" not in prompts["zebra_hunter"].manifest["blocks"]
    assert [d for d, p in prompts.items() if "rare_matcher" in p.manifest["blocks"]] == ["zebra_hunter"]
    # the Lyme card SYN-001 selects actually reaches the context doctor, and only through a cards:environment lens
    assert "env-lyme-northeast" in prompts["context"].manifest["cards"]
    for d, p in prompts.items():
        if "cards:environment" not in p.manifest["blocks"]:
            assert "env-lyme-northeast" not in p.manifest["cards"], d
    # every seated doctor has a prompt
    assert set(filled.values()) <= set(prompts)


# L2 ------------------------------------------------------------------------------------------------------------
def test_l2_no_rule_ids_variables_or_rule_text_in_prompts(mem_ctx, p2cfg):
    _, _, _, prompts = _full_prompts(mem_ctx, p2cfg)
    assert p2cfg.rules
    needles = set()
    for r in p2cfg.rules:
        needles.add(r["rule_id"])
        for k in ("action_text_doctor", "action_text_patient"):
            if r.get(k):
                needles.add(r[k])
    rule_only_vars = set(p2cfg.variables) - {c.removeprefix("c.") for c in p2cfg.triage["signals"]
                                              .get("cardiometabolic_concepts", [])}
    for d, p in prompts.items():
        text = _text(p)
        man = json.dumps(p.manifest, sort_keys=True)
        for n in needles:
            assert n not in text, (d, n)
            assert n not in man, (d, n)
        # no manifest value is a variable name (manifests hold block names, aliases, card ids, nonce, persona)
        values = {str(v) for v in p.manifest.values() if isinstance(v, str)}
        values |= {str(x) for v in p.manifest.values() if isinstance(v, list) for x in v}
        assert not (values & rule_only_vars), (d, values & rule_only_vars)


def test_l2_prompt_builder_cannot_reach_rules():
    """By construction: the builder's signature is (persona, view) only, and the view has no variables or rules."""
    from act.contracts import SnapshotLLMView

    assert list(inspect.signature(build_doctor_prompt).parameters) == ["persona", "view"]
    fields = set(getattr(SnapshotLLMView, "__dataclass_fields__", {}))
    assert fields and not ({"variables", "rules", "fired", "fired_rules", "rules_result"} & fields)


# L3 ------------------------------------------------------------------------------------------------------------
def test_l3_no_race_or_ethnicity_in_any_prompt(mem_ctx, p2cfg):
    value = "Non-Hispanic Black"
    assert value in p2cfg.sensitive["values"]
    snap, view, _, prompts = _full_prompts(mem_ctx, p2cfg, extra_draws=[
        draw("l3", "2025-06-11", [{"concept": "c.race_ethnicity", "kind": "demographic", "value": value}],
             doc_type="clinic_note")])
    # the fact exists in Part 1 (so the test is meaningful) but never reaches the LLM view
    assert any(f["concept_id"] == "c.race_ethnicity" for f in snap.facts())
    assert not any(f["concept_id"] == "c.race_ethnicity" for f in view.facts)
    terms = [*p2cfg.sensitive["concepts"], *p2cfg.sensitive["values"]]
    for d, p in prompts.items():
        text = _text(p)
        for t in terms:
            assert not re.search(rf"(?<![\w-]){re.escape(t)}(?![\w-])", text, flags=re.I), (d, t)
        assert "race/ethnicity" not in text.lower()


# L4 ------------------------------------------------------------------------------------------------------------
def test_l4_shared_prefix_is_byte_identical(mem_ctx, p2cfg):
    _, _, _, prompts = _full_prompts(mem_ctx, p2cfg)
    systems = {p.system.encode() for p in prompts.values()}
    cores = {p.blocks[0].encode() for p in prompts.values()}
    assert len(systems) == 1
    assert len(cores) == 1
    # the per-doctor parts do differ (lens + stance + nonce)
    assert len({p.blocks[2] for p in prompts.values()}) == len(prompts)
    assert len({p.nonce for p in prompts.values()}) == len(prompts)


# L5 ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("sid", ["SYN-001", "SYN-003"])
def test_l5_manifest_ids_exist_in_snapshot(mem_ctx, p2cfg, sid):
    snap, _, _, prompts = _full_prompts(mem_ctx, p2cfg, sid)
    fact_ids = {f["fact_id"] for f in snap.facts()}
    card_ids = {k.split("@", 1)[0] for k in snap.cards}
    for d, p in prompts.items():
        m = p.manifest
        assert m["facts"], d
        for alias in m["facts"]:
            assert alias in snap.fact_alias, (d, alias)
            assert snap.fact_alias[alias] in fact_ids, (d, alias)
        assert set(m["fact_ids"]) == set(m["facts"]), d
        assert set(m["fact_ids"].values()) <= fact_ids, d
        assert set(m["cards"]) <= card_ids, (d, m["cards"], snap.cards)
        assert m["nonce"] == p.nonce and m["doctor_id"] == d
    # every alias written in a prompt line is in that prompt's manifest
    for d, p in prompts.items():
        written = set(re.findall(r"(?<![\w-])f\d+(?![\w-])", "\n".join(p.blocks[:2])))
        assert written <= set(p.manifest["facts"]), (d, written - set(p.manifest["facts"]))


# L6 ------------------------------------------------------------------------------------------------------------
def test_l6_syn001_case_card_at_most_40_lines(mem_ctx, p2cfg):
    _, view, _, prompts = _full_prompts(mem_ctx, p2cfg)
    lines = render_core(view)
    assert 0 < len(lines) <= 40
    core = prompts["generalist"].blocks[0]
    assert len(core.splitlines()) <= 40
    assert core.splitlines()[0].startswith("CASE  SYN-001")
    assert "depth: full" in core.splitlines()[0]
