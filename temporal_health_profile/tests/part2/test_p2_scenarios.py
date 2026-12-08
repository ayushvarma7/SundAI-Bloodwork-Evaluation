"""Section 10.2 scenarios, end to end through the pipeline on the scripted fake model.

The fake scripts (tests/fixtures/part2/fake_llm_scripts) are test doubles: these tests check the mechanics
(routing, isolation, digest, verification, consolidation, the loop) and the scenario expectations that depend on
them. Real-model quality is covered by the `llm`-marked tests and the eval's real-model mode.
"""
from __future__ import annotations

import pytest

from act.scenario_run import evaluate, run_scenario
from act.scenarios import scenario_ids
from tests.part2.helpers import fixture_cfg

pytestmark = pytest.mark.unit

# SYN-001 must include `DM_RANGE_A1C`, a pathway-A rule ("no known diabetes"). SYN-001 has a recorded type 2
# diabetes condition, so the real rules engine evaluates them on pathway B and the rule cannot fire. This is a
# conflict between the scenario table and the rules track's semantics (ADR P2-011), left visible, not weakened.
# SYN-001 is deferred by the owner (2026-12-07: nothing rules-related changes for now).
# SYN-002 (family-history citation) was the second conflict; resolved by VibeCoded PR-012: a first-degree family
# history keeps the case off the quick pass, so doctors who can see and cite it are seated.
KNOWN_CONFLICT = {("SYN-001", "rule_entry", "DM_RANGE_A1C")}


@pytest.mark.parametrize("sid", scenario_ids())
def test_scenario_expectations(mem_ctx, tmp_path, sid):
    cfg = fixture_cfg()
    s, out, pipe = run_scenario(mem_ctx, cfg, sid, workdir=tmp_path / "p2")
    ev = evaluate(out, s["expectations"], pipe.store)
    bad = [r for r in ev["rows"] if not r["ok"]]
    xfail = [r for r in bad if (sid, r["exp"]["type"], r["exp"].get("rule_id")) in KNOWN_CONFLICT]
    real = [r for r in bad if r not in xfail]
    assert not real, [(r["kind"], r["exp"], r["detail"]) for r in real]
    # zero-tolerance scans hold on every scenario run
    assert out.scans == {"isolation": [], "boundary": [], "sensitive": []}
    # nothing fired is missing from the final plan, and rule text is verbatim (C4, C6 on real runs)
    in_plan = {ri.rule["rule_id"]: ri.rule for e in out.plan.entries for ri in e.rule_items}
    for fr in out.rules.fired:
        assert in_plan.get(fr.rule["rule_id"]) == fr.rule
    if xfail:
        pytest.xfail(f"known scenario/rules-track conflict (ADR P2-011): {[r['exp'] for r in xfail]}")


def test_syn002_family_history_cited_when_doctors_are_seated(mem_ctx, tmp_path):
    """The SYN-002 expectation holds when doctors with the family_history lens are seated (small depth)."""
    s, out, pipe = run_scenario(mem_ctx, fixture_cfg(), "SYN-002", workdir=tmp_path / "p2", force_depth="small")
    ev = evaluate(out, s["expectations"], pipe.store)
    assert all(r["ok"] for r in ev["rows"]), ev["rows"]
