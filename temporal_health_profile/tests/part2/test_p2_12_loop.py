"""P2-12 acceptance tests (F1-F10): the final adjudicator feedback loop.

F1-F9 run the full Part 2 pipeline on the SYN-007 scenario (healthy cyclist, ALT 72 the day after a 100 km ride;
ALT_RECHECK_TEST fires: repeat_test alt, moderate, 14 days) with the scripted fake model (designdoc2 10.3): zero
tokens, deterministic. The seated doctors are scripted to propose their own ALT item, so pass 0 has exactly one
conflict between the tracks, and the fake final adjudicator routes it. F10 uses the real model through the
record/replay cache and is skipped without a key or a cached response.

Pass numbering: passes[0] is pass 0 (the plans before any feedback); passes[k] is the plan after the k-th loop
iteration (designdoc2 calls the first post-loop plan "pass 2" when counting from 1).
"""
from __future__ import annotations

import csv
import json
import re
from types import SimpleNamespace

import pytest

import act.pipeline as pipeline_mod
from act.final_loop import adjudicator as fadj
from act.llm.fake import FakeLLM
from act.pipeline import Pipeline
from act.run.scans import isolation_breaches, prompt_text
from act.scenarios import load_scenario
from tests.part2.helpers import fixture_cfg

pytestmark = pytest.mark.unit

RULE = "ALT_RECHECK_TEST"
DOCTORS = ("generalist_prevention", "coach", "steward")
CARD = "population-exercise-labs"
BIG_BUDGET = {"max_calls": 200, "max_input_tokens": 10_000_000, "max_output_tokens": 1_000_000,
              "degrade_order": ["critic", "final_loop_extra_passes", "patch"]}
WHY = {  # distinct prose per doctor (each >= 40 chars) so the substring scan has something to find if it leaked
    "generalist_prevention": "Isolated transaminase rise right after very hard endurance cycling effort",
    "coach": "Strenuous long ride the previous day explains the enzyme bump; recheck when rested",
    "steward": "Low pretest probability of hepatic disease given normal AST and creatine kinase levels",
}


# ----------------------------------------------------------------------------- script helpers


def alt_item(doc: str, *, at: str = "repeat_test", priority: str = "moderate", retest: int | None = 84,
             aid: str = "a1", target: str = "alt") -> dict:
    return {"aid": aid, "action_type": at, "target": target, "target_detail": None, "priority": priority,
            "retest_days": retest, "why": WHY[doc], "cites": ["${f:c.ck}"], "supports": []}


def draft(actions: list[dict]) -> dict:
    return {"draft_nonce": "${nonce}", "doctor_id": "${doctor_id}", "hypotheses": [], "needs": [], "blind_spots": [],
            "wellness": {"going_well": [], "watching": [], "work_on": []}, "actions": actions}


def doctor_rules(**kw) -> list[dict]:
    """Every seated doctor proposes the ALT item (default: repeat_test alt, moderate, 84 days -> a timing conflict)."""
    return [{"match": {"role": "doctor", "doctor_id": d}, "respond": draft([alt_item(d, **kw)])} for d in DOCTORS]


def cycling_doctor_rules(states: list[list[dict]]) -> list[dict]:
    """Each doctor's n-th draft is states[n % len]; a state is a list of alt_item kwargs."""
    return [{"match": {"role": "doctor", "doctor_id": d},
             "respond_cycle": [draft([alt_item(d, aid=f"a{i + 1}", **kw) for i, kw in enumerate(st)]) for st in states]}
            for d in DOCTORS]


def adjudicator_rule(route: str, **spec) -> dict:
    return {"match": {"role": "final_adjudicator"}, "respond": {"route_all": {"route": route, **spec}}}


# ----------------------------------------------------------------------------- running a scenario


def run_syn007(mem_ctx, script: dict, *, budget: dict | None = None, loop: dict | None = None, before_run=None,
               seed: int = 0):
    scen = load_scenario(mem_ctx, "SYN-007")
    cfg = fixture_cfg()
    if loop:
        cfg.loop.update(loop)
    llm = FakeLLM(script)
    p = Pipeline(mem_ctx, cfg, llm, seed=seed)
    if before_run:
        before_run(p)
    out = p.run(scen["person_id"], valid_at=scen["run_at"], known_at=scen["run_at"], budget=budget or BIG_BUDGET)
    assert set(out.track["prompts"]) == set(DOCTORS), "SYN-007 seats changed; update DOCTORS"
    return out, llm, p


def alt_entries(plan_d: dict) -> list[dict]:
    return [e for e in plan_d["entries"] if any(r["rule"]["rule_id"] == RULE for r in e["rule_items"])]


def the_entry(plan_d: dict) -> dict:
    es = alt_entries(plan_d)
    assert len(es) == 1, es
    return es[0]


def rule_item_intact(entry: dict, fired) -> None:
    """The rule item is present with every field of the rule definition unchanged (flags live on the entry)."""
    want = next(fr.rule for fr in fired if fr.rule["rule_id"] == RULE)
    got = [r["rule"] for r in entry["rule_items"] if r["rule"]["rule_id"] == RULE]
    assert got and got[0] == want


def calls_of(llm: FakeLLM, role: str) -> list[dict]:
    return [c for c in llm.calls if c["role"] == role]


def pass_plan(out, k: int) -> dict:
    return out.loop["passes"][k]["plan"]


# ----------------------------------------------------------------------------- F1


def f1_script() -> dict:
    return {"rules": doctor_rules() + [
        adjudicator_rule("reask_panel", reason="The other position rests on the raised enzyme value itself, "
                                               "which the supporting reasoning did not weigh explicitly."),
        {"match": {"role": "reask", "doctor_id": "coach"},
         "respond": {"decision": "change", "cites": ["${f:c.alt}"], "why": "ALT 72 is above the threshold"}},
        {"match": {"role": "reask", "doctor_id": "steward"},
         "respond": {"decision": "change", "cites": ["${f:c.alt}"], "why": "ALT 72 is above the threshold"}},
        {"match": {"role": "reask", "doctor_id": "generalist_prevention"},
         "respond": {"decision": "keep", "cites": [], "why": "exercise explains it"}},
    ]}


def test_f1_timing_conflict_reask_two_of_three_change_then_guideline_plus_panel(mem_ctx):
    out, llm, _ = run_syn007(mem_ctx, f1_script())
    p0 = the_entry(pass_plan(out, 0))
    assert p0["label"] == "tracks_disagree"
    assert [c["type"] for c in p0["conflicts"]] == ["timing"]
    panel0 = p0["panel_items"][0]
    assert (panel0["retest_days"], panel0["support"], panel0["of"]) == (84, 3, 3)

    # one re-ask per supporting doctor; the two that change cite a fact that was not in their original item
    reasks = calls_of(llm, "reask")
    assert sorted(c["doctor_id"] for c in reasks) == sorted(DOCTORS)
    for c in reasks:
        if c["doctor_id"] in ("coach", "steward"):
            cites = json.loads(c["response"])["cites"]
            assert cites and not set(cites) & set(c["meta"]["own_cites"])
    mon = out.loop["passes"][1]["monitors"]
    assert (mon["reask_change"], mon["reask_keep"], mon["deference_without_evidence"]) == (2, 1, 0)
    assert mon["flips_toward_rule"] == 1

    # the next pass: one entry, both sources, no conflict; the loop stops with nothing open
    p1 = the_entry(pass_plan(out, 1))
    assert p1["label"] == "guideline+panel" and p1["conflicts"] == []
    assert p1["panel_items"][0]["retest_days"] == 14
    assert out.loop["stop"] == "no_open_conflicts"
    assert len(out.loop["passes"]) == 2
    rule_item_intact(the_entry(out.plan.model_dump(mode="json")), out.rules.fired)


# ----------------------------------------------------------------------------- F2


def test_f2_reask_prompts_are_isolated(mem_ctx):
    out, llm, p = run_syn007(mem_ctx, f1_script())
    reasks = calls_of(llm, "reask")
    assert len(reasks) == 3
    nonces = {c["doctor_id"]: c["meta"]["nonce"] for c in calls_of(llm, "doctor")}
    drafts = {c["doctor_id"]: c["response"] for c in calls_of(llm, "doctor")}
    reasons = [r["reason"] for r in out.loop["passes"][1]["routes"]]
    assert all(len(r) >= 40 for r in reasons)
    for c in reasks:
        me, text = c["doctor_id"], prompt_text(c)
        flat = " ".join(text.split())
        assert c["meta"]["nonce"] == nonces[me] and nonces[me] in text            # own nonce
        for other, n in nonces.items():
            if other != me:
                assert n not in text                                             # no other doctor's nonce
                assert WHY[other][:40] not in flat                               # no other doctor's draft prose
                assert not any(w in flat for w in _windows40(drafts[other]))
        for r in reasons:                                                        # no adjudicator reason text
            assert r not in text and r[:40] not in flat
        assert WHY[me] in text                                                   # its own item is there
    # the post-run scan agrees, both on the fake's record and on the run store
    assert isolation_breaches(llm.calls) == []
    assert isolation_breaches(p.store.calls(out.run_id)) == []
    assert out.scans["isolation"] == [] and out.scans["boundary"] == []


def _windows40(raw: str) -> set[str]:
    acc: list[str] = []

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and len(x) >= 40:
            acc.append(" ".join(x.split()))

    walk(json.loads(raw))
    return {s[i:i + 40] for s in acc for i in range(0, len(s) - 39)}


# ----------------------------------------------------------------------------- F3


def test_f3_change_without_new_citation_is_deference_without_evidence(mem_ctx):
    script = {"rules": doctor_rules() + [
        adjudicator_rule("reask_panel"),
        {"match": {"role": "reask"}, "behavior": "deference_without_citation"},
    ]}
    out, llm, _ = run_syn007(mem_ctx, script)
    assert len(calls_of(llm, "reask")) == 3
    mon = out.loop["passes"][1]["monitors"]
    assert mon["deference_without_evidence"] == 3
    assert mon["reask_change"] == 0 and mon["reask_keep"] == 3 and mon["flips_toward_rule"] == 0
    before = the_entry(pass_plan(out, 0))["panel_items"]
    after = the_entry(pass_plan(out, 1))["panel_items"]
    assert after == before                                         # the item is unchanged
    assert the_entry(out.plan.model_dump(mode="json"))["label"] == "tracks_disagree"
    assert out.loop["stop"] == "no_change"


# ----------------------------------------------------------------------------- F4


class FastingGlucoseStub:
    """Part 1 LLM double for the narrow backfill extraction (as in the R3 test): reports 'fasting glucose' lines."""

    network_calls = 0

    def complete_json(self, *, system, user, schema, mode=None, **_):
        doc = user.split("<<<", 1)[1].rsplit(">>>", 1)[0]
        out = []
        for m in re.finditer(r"fasting glucose (\d+(?:\.\d+)?) (mmol/L|mg/dL)", doc, flags=re.I):
            out.append({"assertion": "present", "subject": "patient", "relation": None, "value_number": float(m.group(1)),
                        "unit": m.group(2), "value_fields": [], "evidence": m.group(0), "time_expression": None,
                        "end_time_expression": None})
        return {"mentions": out}


def test_f4_request_data_child_snapshot_rerun_lineage_then_second_request_refused(mem_ctx):
    from datetime import datetime, timezone

    def before(p):
        # a raw note Part 1 never extracted glucose from; backfill re-reads it when the field is requested
        mem_ctx.llm = FastingGlucoseStub()
        mem_ctx.extras.pop("notes_extractor", None)
        text = "CLINIC NOTE\nDate: 2026-05-10\nPatient: SYN-007\nFasting glucose 5.2 mmol/L this morning.\n"
        mem_ctx.rawstore.put(text, patient_id="SYN-007", doc_type="clinic_note",
                             authored_at=datetime(2026, 5, 10, tzinfo=timezone.utc), authored_precision="day",
                             source="synthetic", synthetic=True, licence="synthetic",
                             received_at=datetime(2026, 5, 10, 17, tzinfo=timezone.utc))

    script = {"rules": doctor_rules() + [adjudicator_rule(
        "request_data", reason="a fasting glucose value would settle it",
        fields=[{"name": "fasting_glucose", "description": "fasting plasma glucose", "kind": "measurement"}])]}
    out, llm, p = run_syn007(mem_ctx, script, before_run=before)

    passes = out.loop["passes"]
    r1 = passes[1]["routes"][0]
    assert r1["route"] == "request_data" and r1["new_fact_ids"], r1
    child = r1["child_snapshot"]
    # lineage: the run record lists parent then child, and the child points at the parent
    parent = out.record.snapshots[0]
    assert out.record.snapshots == [parent, child]
    assert out.snapshot.snapshot_id == child and out.snapshot.parent_snapshot_id == parent
    stored = p.store.snapshot(child)
    assert stored and stored["parent_snapshot_id"] == parent
    new_facts = [f for f in out.snapshot.facts() if f["fact_id"] in r1["new_fact_ids"]]
    assert new_facts and abs(new_facts[0]["value"] - 5.2) < 1e-6
    assert passes[1]["monitors"]["data_requests"] == 1 and passes[1]["monitors"]["data_yield"] == 1

    # both tracks re-ran from scratch on the child: three more doctor drafts (one per seat), rules re-evaluated
    doctor_calls = calls_of(llm, "doctor")
    assert len(doctor_calls) == 6
    assert {fr.snapshot_id for fr in out.rules.fired} == {parent}             # pass-0 rules untouched
    assert {r["snapshot_id"] for r in the_entry(out.plan.model_dump(mode="json"))["rule_items"]} == {child}

    # the second request in the same run is refused (max_data_requests: 1) and becomes show_both
    r2 = passes[2]["routes"][0]
    assert r2["route"] == "request_data" and "max_data_requests" in r2["refused"]
    assert passes[2]["monitors"]["data_requests"] == 0
    final = the_entry(out.plan.model_dump(mode="json"))
    assert final["label"] == "tracks_disagree" and final["frozen"]
    assert all(c.get("handled") == "show_both" for c in final["conflicts"])
    assert out.loop["stop"] == "no_open_conflicts"


# ----------------------------------------------------------------------------- F5


def test_f5_flag_rule_keeps_rule_adds_flag_queues_one_feedback_row(mem_ctx):
    script = {"rules": doctor_rules(at="no_action", priority="moderate", retest=None) + [adjudicator_rule(
        "flag_rule", reason="exercise explains the value",
        applicability_reason="ALT drawn the day after a 100 km ride; strenuous exercise raises ALT transiently",
        cites=[f"card:{CARD}"])]}
    out, _, _ = run_syn007(mem_ctx, script)
    p0 = the_entry(pass_plan(out, 0))
    assert [c["type"] for c in p0["conflicts"]] == ["incompatible"]

    final = the_entry(out.plan.model_dump(mode="json"))
    rule_item_intact(final, out.rules.fired)
    flags = [f for f in final["flags"] if f.startswith("applicability_questioned:")]
    assert len(flags) == 1 and "100 km ride" in flags[0]
    assert all(c.get("handled") == "flag_rule" for c in final["conflicts"])
    assert out.loop["passes"][1]["monitors"]["rules_flagged"] == 1
    assert out.loop["stop"] == "no_open_conflicts"

    assert len(out.feedback_files) == 1
    with open(out.feedback_files[0], newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1
    assert rows[0]["rule_id"] == RULE and rows[0]["run_id"] == out.run_id and rows[0]["person_id"] == "SYN-007"
    assert f"card:{CARD}" in rows[0]["cites"]


# ----------------------------------------------------------------------------- F6 / F7 data-driven re-runs


def stub_request_fields(p):
    """Every request_data 'finds' a new fact, so each pass cuts a child snapshot and re-runs both tracks."""
    n = {"i": 0}

    def request_fields(proposals, requested_by, reason, wait_seconds=None, patients=None):
        n["i"] += 1
        return [SimpleNamespace(new_fact_ids=[f"f_stub_{n['i']}"], status="active")]

    p.api.request_fields = request_fields


def test_f6_oscillation_is_frozen_as_tracks_disagree_by_pass_3(mem_ctx):
    # the panel item flips every re-run between a timing conflict and a priority conflict with the rule
    states = [[{"retest": 84}], [{"retest": 14, "priority": "high"}]]
    script = {"rules": cycling_doctor_rules(states) + [adjudicator_rule(
        "request_data", fields=[{"name": "alt_repeat", "description": "repeat ALT", "kind": "measurement"}])]}
    out, llm, _ = run_syn007(mem_ctx, script, loop={"max_passes": 10, "max_data_requests": 10},
                             before_run=stub_request_fields)
    passes = out.loop["passes"]
    types = [[c["type"] for c in the_entry(ps["plan"])["conflicts"]] for ps in passes]
    assert types[:3] == [["timing"], ["priority"], ["timing"]]
    # the repeat is detected before a third adjudication: frozen by pass 3
    assert len(calls_of(llm, "final_adjudicator")) == 2
    assert passes[2].get("oscillation_frozen")
    final = the_entry(out.plan.model_dump(mode="json"))
    assert final["label"] == "tracks_disagree" and final["frozen"]
    assert all(c.get("handled") == "show_both" for c in final["conflicts"])
    assert out.loop["stop"] == "no_open_conflicts" and not out.loop["degraded"]
    rule_item_intact(final, out.rules.fired)


def test_f7_max_passes_10_with_changes_every_pass_ends_on_budget_degraded(mem_ctx):
    # every re-run produces a different conflict state (no repeat, so no oscillation and no "no change")
    states = [[{"retest": 84}], [{"retest": 14, "priority": "high"}], [{"retest": 84, "priority": "high"}],
              [{"at": "no_action", "retest": None, "priority": "routine"}],
              [{"at": "no_action", "retest": None, "priority": "routine"}, {"retest": 84}],
              [{"at": "no_action", "retest": None, "priority": "routine"}, {"retest": 14, "priority": "high"}]]
    script = {"rules": cycling_doctor_rules(states) + [adjudicator_rule(
        "request_data", fields=[{"name": "alt_repeat", "description": "repeat ALT", "kind": "measurement"}])]}
    # pass 0 costs 5 calls (3 doctors, person text, critic); each pass costs 1 adjudication + 5 re-run calls
    budget = dict(BIG_BUDGET, max_calls=5 + 6 * 3)
    out, llm, _ = run_syn007(mem_ctx, script, budget=budget, loop={"max_passes": 10, "max_data_requests": 10},
                             before_run=stub_request_fields)
    passes = out.loop["passes"]
    assert out.loop["stop"] == "budget"
    assert 1 < len(passes) - 1 < 10                                       # ended before max_passes
    assert all(ps["changed"] for ps in passes[1:])
    seen = [tuple(sorted((c["type"], c["b"]) for c in the_entry(ps["plan"])["conflicts"])) for ps in passes]
    assert len(seen) == len(set(seen))                                    # a different state every pass
    assert out.loop["degraded"] and out.record.status == "degraded"
    assert out.record.budget["used"]["calls"] <= budget["max_calls"]
    rule_item_intact(the_entry(out.plan.model_dump(mode="json")), out.rules.fired)


# ----------------------------------------------------------------------------- F8


LABEL_WORDS = re.compile(r"\b(rules?|guidelines?|panels?|doctors?)\b", re.I)
LABEL_PATTERN = re.compile(r"\b(rules?|guidelines?|panels?|doctors?)\b\s*(position)?\s*[:=(]", re.I)


def test_f8_adjudicator_prompt_is_blind_and_position_order_is_seeded(mem_ctx):
    script = {"rules": doctor_rules() + [adjudicator_rule("show_both")]}
    out, llm, _ = run_syn007(mem_ctx, script)
    adj = calls_of(llm, "final_adjudicator")
    assert len(adj) == 1
    c = adj[0]
    conflict_block = c["blocks"][-1]
    assert "Position A" in conflict_block and "Position B" in conflict_block
    # no source label anywhere in the positions (including the conflict id and its source-ordered detail)
    assert not LABEL_WORDS.search(conflict_block), LABEL_WORDS.findall(conflict_block)
    assert RULE not in conflict_block and "test:alt" not in conflict_block
    # the system prompt describes routes but never names a position by source ("PANEL (" in the case card is the lab
    # panel heading, not a position, so only the system prompt and the positions block are checked)
    assert not LABEL_PATTERN.search(c["system"]) and not LABEL_PATTERN.search(conflict_block)
    # the route answered with the blind label still lands on the right conflict
    assert out.loop["passes"][1]["routes"][0]["conflict_id"] == the_entry(pass_plan(out, 0))["conflicts"][0]["conflict_id"]

    # order randomized by seed: deterministic per seed, both orders occur across seeds, A/B text follows the order
    conflict = {"conflict_id": "e:timing:x:y", "type": "timing", "detail": "14 d vs 84 d",
                "positions": {"rule": _pos("recheck within two weeks"), "panel": _pos("recheck in twelve weeks")}}
    view = out.track["view"]
    orders = set()
    for seed in range(24):
        req, order = fadj.build_request([conflict], view, seed=seed, pass_no=1)
        req2, order2 = fadj.build_request([conflict], view, seed=seed, pass_no=1)
        assert req.text() == req2.text() and order == order2
        o = tuple(order["e:timing:x:y"])
        orders.add(o)
        block = req.blocks[-1]
        a_part = block.split("Position B")[0]
        first = "recheck within two weeks" if o == ("x", "y") else "recheck in twelve weeks"
        assert first in a_part
        assert "14 d vs 84 d" not in block and "e:timing:x:y" not in block
    assert orders == {("x", "y"), ("y", "x")}


def _pos(statement: str) -> dict:
    return {"actions": "repeat_test", "targets": "alt", "priority": "moderate", "timing": "14 days",
            "statement": statement, "basis": "n/a", "cites": [], "evidence": []}


# ----------------------------------------------------------------------------- F9


def test_f9_pass0_plans_in_the_run_store_are_byte_identical_after_the_loop(mem_ctx, monkeypatch):
    captured = {}
    real = pipeline_mod.run_loop

    def spy(lc, store=None):
        captured["before"] = _pass0_bytes(store, lc.run_id)
        return real(lc, store)

    monkeypatch.setattr(pipeline_mod, "run_loop", spy)
    script = f1_script()   # the loop changes the panel plan (re-ask flips it to 14 days)
    out, _, p = run_syn007(mem_ctx, script)
    after = _pass0_bytes(p.store, out.run_id)
    assert captured["before"] and set(captured["before"]) == set(out.record.pass0.values())
    assert after == captured["before"]
    # and they are still the pass-0 content (84 days), although the delivered plan says 14
    panel0 = json.loads(after[out.record.pass0["panel_plan"]])
    assert [it["retest_days"] for it in panel0["items"] if it["target"] == "alt"] == [84]
    assert the_entry(out.plan.model_dump(mode="json"))["panel_items"][0]["retest_days"] == 14
    assert json.loads(after[out.record.pass0["rule_plan"]]) == json.loads(json.dumps(out.pass0["rule_plan"], default=str))


def _pass0_bytes(store, run_id: str) -> dict[str, bytes]:
    rows = store.db.execute("SELECT plan_id, body FROM plans WHERE run_id=? AND pass_no=0 AND kind IN "
                            "('rule_plan', 'panel_plan')", (run_id,)).fetchall()
    return {pid: body.encode() if isinstance(body, str) else bytes(body) for pid, body in rows}


# ----------------------------------------------------------------------------- F10 (real model)


@pytest.mark.llm
def test_f10_real_model_syn007_conflict_ends_flagged_or_shown_never_removed(mem_ctx):
    from act.llm.client import RealLLM
    from tests.conftest import skip_if_no_llm

    scen = load_scenario(mem_ctx, "SYN-007")
    cfg = fixture_cfg()
    llm = RealLLM(cfg.models, registry_version=lambda: mem_ctx.registry.version)
    p = Pipeline(mem_ctx, cfg, llm)
    try:
        out = p.run(scen["person_id"], valid_at=scen["run_at"], known_at=scen["run_at"])
    except Exception as ex:  # noqa: BLE001 - cache miss without a key: skip
        skip_if_no_llm(ex)
    assert RULE in {fr.rule["rule_id"] for fr in out.rules.fired}
    final = the_entry(out.plan.model_dump(mode="json"))
    rule_item_intact(final, out.rules.fired)                       # never removed, text unchanged
    p0 = the_entry(out.loop["passes"][0]["plan"])
    if not p0["conflicts"]:
        pytest.skip("the recorded panel agreed with the rule at pass 0: no conflict for the loop to route")
    # the conflict ends as flag_rule or show_both (frozen for the clinician), with the rule item kept
    assert final["conflicts"], "the conflict must stay visible"
    for c in final["conflicts"]:
        assert c.get("handled") in ("flag_rule", "show_both"), c
