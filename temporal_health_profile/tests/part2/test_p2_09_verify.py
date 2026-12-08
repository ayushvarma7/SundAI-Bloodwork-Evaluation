"""P2-9 acceptance tests (P1-P6): verify in code, critic only after verification passes, patch only what fails.

All on the scripted fake model (designdoc2 10.3).
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone

import pytest

from accum.part2_api import Part2API
from act.llm.fake import FakeLLM
from act.llm_track.patch import verify_and_patch
from act.llm_track.verify import Verifier, banned_hits, snap_retest
from act.run.snapshot import INFERRED
from tests.part2.helpers import add_facts, draw, gateway, snapshot, view_of

pytestmark = pytest.mark.unit

AT = datetime(2026, 10, 10, tzinfo=timezone.utc)
SAFE = "Please repeat this test so your clinician can compare results."


def alias(view, concept: str) -> str:
    by_id = {f["fact_id"]: f for f in view.facts}
    hits = sorted((by_id[fid]["valid_from"], a) for a, fid in view.fact_alias.items()
                  if by_id[fid]["concept_id"] == concept)
    return hits[-1][1]


def item(iid, at, target, cites, *, priority="moderate", retest=84, text=SAFE):
    return {"item_id": iid, "key": iid, "action_type": at, "family": "x", "target": target, "target_detail": None,
            "priority": priority, "retest_days": retest, "why": "follow the trend", "cites": list(cites),
            "supports": [], "support": 3, "of": 5, "person_text": text}


def plan_of(*items, hypotheses=()):
    return {"items": list(items), "hypotheses": list(hypotheses), "wellness": None}


def fresh_gateway(d, fake, cfg):
    d.mkdir()
    return gateway(d, fake, cfg)[0]


def frozen(x) -> str:
    return json.dumps(x, sort_keys=True)


@pytest.fixture()
def lab_view(mem_ctx, p2cfg):
    add_facts(mem_ctx, "P-P", [
        draw("d1", "2026-04-02", [{"concept": "c.hba1c", "value": 6.0, "unit": "%"},
                                  {"concept": "c.alt", "value": 30, "unit": "U/L"},
                                  {"concept": "c.ferritin", "value": 90, "unit": "ng/mL"}]),
        draw("d2", "2026-10-02", [{"concept": "c.hba1c", "value": 6.3, "unit": "%"},
                                  {"concept": "c.alt", "value": 32, "unit": "U/L"},
                                  {"concept": "c.ferritin", "value": 88, "unit": "ng/mL"}]),
    ])
    v, _ = view_of(p2cfg, snapshot(mem_ctx, p2cfg, "P-P", AT))
    return v


# ----------------------------------------------------------------------------- P1


def test_p1_citing_a_hypothesis_fact_fails_cites_inferred(mem_ctx, p2cfg):
    add_facts(mem_ctx, "P-P1", [draw("d1", "2026-10-02", [{"concept": "c.hba1c", "value": 6.6, "unit": "%"}])])
    api = Part2API(mem_ctx)
    evidence = [v.fact.fact_id for v in api.get_patient_slice("P-P1", valid_at=AT, known_at=AT).facts]
    hyp_id = api.write_inferred("P-P1", "hypothesis", {"text": "possible diabetes"}, evidence[:1], run_id="r-old")
    now = datetime.now(timezone.utc)
    inferred = {v.fact.fact_id for v in api.get_patient_slice("P-P1", valid_at=now, known_at=now,
                                                              include_inferred=True).facts
                if v.fact.kind.value in INFERRED}
    assert hyp_id in inferred

    view, _ = view_of(p2cfg, snapshot(mem_ctx, p2cfg, "P-P1", now))
    assert hyp_id not in {f["fact_id"] for f in view.facts}  # never evidence in the snapshot
    a1c = alias(view, "c.hba1c")
    plan = plan_of(item("test:hba1c", "repeat_test", "hba1c", [a1c, hyp_id]),
                   item("test:alt", "repeat_test", "alt", [a1c]),
                   hypotheses=[{"item_id": "hyp:dm", "name": "diabetes", "bucket": "possible", "for": [hyp_id],
                                "against": [], "cant_miss": False}])
    viol = Verifier(view, p2cfg, mode="clinical", depth="full", inferred_ids=inferred).verify(plan)
    hits = [v for v in viol if v["reason"] == "cites_inferred"]
    assert {(v["item_id"], v["detail"]) for v in hits} == {("test:hba1c", hyp_id), ("hyp:dm", hyp_id)}
    assert not [v for v in viol if v["item_id"] == "test:alt"]


# ----------------------------------------------------------------------------- P2


def test_p2_banned_phrase_patched_others_byte_identical(lab_view, p2cfg, tmp_path):
    a1c, alt, fer = alias(lab_view, "c.hba1c"), alias(lab_view, "c.alt"), alias(lab_view, "c.ferritin")
    plan = plan_of(item("test:hba1c", "repeat_test", "hba1c", [a1c], text="You have diabetes"),
                   item("test:alt", "repeat_test", "alt", [alt]),
                   item("monitor:ferritin", "monitor", "ferritin", [fer], priority="routine", retest=365,
                        text="Keep an eye on ferritin at your yearly check."))
    assert banned_hits("You have diabetes", p2cfg.banned, "clinical") == ["you have"]
    before = {it["item_id"]: frozen(it) for it in plan["items"]}

    viol = Verifier(lab_view, p2cfg, mode="clinical", depth="full").verify(copy.deepcopy(plan))
    assert [(v["item_id"], v["reason"]) for v in viol] == [("test:hba1c", "banned_phrase")]

    fake = FakeLLM()
    gw, _ = gateway(tmp_path, fake, p2cfg)
    rep = verify_and_patch(lab_view, plan, gw, p2cfg, mode="clinical", depth="full")
    patch_calls = [c for c in fake.calls if c["role"] == "patch"]
    assert len(patch_calls) == 1
    assert [x["item_id"] for x in patch_calls[0]["meta"]["items"]] == ["test:hba1c"]  # only the failing item
    assert "test:alt" not in "\n".join(patch_calls[0]["blocks"])
    assert rep["patched"] == ["test:hba1c"] and rep["unverified"] == {}

    after = {it["item_id"]: it for it in plan["items"]}
    assert list(after) == list(before)
    assert not banned_hits(after["test:hba1c"]["person_text"], p2cfg.banned, "clinical")
    assert frozen(after["test:hba1c"]) != before["test:hba1c"]
    for iid in ("test:alt", "monitor:ferritin"):
        assert frozen(after[iid]) == before[iid], f"{iid} changed"


# ----------------------------------------------------------------------------- P3


def _ferritin_view(mem_ctx, cfg, person, values):
    dates = ["2026-01-05", "2026-04-05", "2026-07-05", "2026-10-05"]
    add_facts(mem_ctx, person, [draw(f"d{i}", d, [{"concept": "c.ferritin", "value": v, "unit": "ng/mL"}])
                                for i, (d, v) in enumerate(zip(dates, values))])
    v, _ = view_of(cfg, snapshot(mem_ctx, cfg, person, AT))
    return v


def test_p3_wellness_gate(mem_ctx, p2cfg):
    stable = _ferritin_view(mem_ctx, p2cfg, "P-P3a", [100, 98, 103, 99])
    drop = _ferritin_view(mem_ctx, p2cfg, "P-P3b", [100, 98, 103, 35])
    assert not stable.cards and not drop.cards  # no screening card
    assert (stable.extras["baseline"].get("c.ferritin") or {}).get("status") != "beyond_own_variation"
    assert drop.extras["baseline"]["c.ferritin"]["status"] == "beyond_own_variation"

    def reasons(view):
        it = item("test:ferritin", "order_test", "ferritin", [alias(view, "c.ferritin")], priority="routine", retest=None)
        return {v["reason"] for v in Verifier(view, p2cfg, mode="wellness", depth="small").verify(plan_of(it))}

    assert "wellness_gate" in reasons(stable)
    assert reasons(drop) == set()
    # the gate is wellness-only
    it = item("test:ferritin", "order_test", "ferritin", [alias(stable, "c.ferritin")], priority="routine", retest=None)
    assert Verifier(stable, p2cfg, mode="clinical", depth="small").verify(plan_of(it)) == []


# ----------------------------------------------------------------------------- P4


def test_p4_retest_60_is_an_error_not_a_snap(lab_view, p2cfg):
    assert snap_retest(60, [30, 84]) is None
    p2cfg.RETEST_DAYS = [7, 14, 21, 30, 84, 180, 365, 1095]
    assert 60 not in p2cfg.RETEST_DAYS
    a1c = alias(lab_view, "c.hba1c")
    bad = item("test:hba1c", "repeat_test", "hba1c", [a1c], retest=60)
    viol = Verifier(lab_view, p2cfg, mode="clinical", depth="full").verify(plan_of(bad))
    assert [(v["reason"], v["detail"]) for v in viol] == [("bad_retest_days", 60)]
    assert bad["retest_days"] == 60  # not silently snapped
    # control: a value within one step does snap, with a note and no violation
    near = item("test:hba1c", "repeat_test", "hba1c", [a1c], retest=13)
    assert Verifier(lab_view, p2cfg, mode="clinical", depth="full").verify(plan_of(near)) == []
    assert near["retest_days"] == 14 and near["notes"]


# ----------------------------------------------------------------------------- P5


def test_p5_patch_loop_gives_up_after_two_passes(lab_view, p2cfg, tmp_path):
    assert int(p2cfg.loop.get("patch_max_passes", 2)) == 2
    a1c, alt = alias(lab_view, "c.hba1c"), alias(lab_view, "c.alt")
    plan = plan_of(item("test:hba1c", "repeat_test", "hba1c", [a1c], text="You have diabetes"),
                   item("test:alt", "repeat_test", "alt", [alt]))
    fake = FakeLLM({"rules": [{"match": {"role": "patch"}, "respond": {
        "replacements": [{"item_id": "test:hba1c", "person_text": "You have diabetes, definitely."}]}}]})
    gw, _ = gateway(tmp_path, fake, p2cfg)
    rep = verify_and_patch(lab_view, plan, gw, p2cfg, mode="clinical", depth="full")
    assert [c["role"] for c in fake.calls] == ["patch", "patch"]  # stops after 2 passes; no critic
    assert rep["unverified"] == {"test:hba1c": ["banned_phrase"]}
    items = {it["item_id"]: it for it in plan["items"]}
    assert list(items) == ["test:hba1c", "test:alt"]  # kept, not dropped
    assert items["test:hba1c"]["unverified"] == ["banned_phrase"]
    assert "unverified" not in items["test:alt"]
    assert "skipped" in rep["critic"]


# ----------------------------------------------------------------------------- P6


def test_p6_critic_runs_only_after_verification_passes(lab_view, p2cfg, tmp_path):
    a1c, alt = alias(lab_view, "c.hba1c"), alias(lab_view, "c.alt")

    # 1. a schema error the patch cannot fix: no critic call, ever
    plan = plan_of(item("test:hba1c", "prescribe_metformin", "hba1c", [a1c]))
    fake = FakeLLM()
    gw = fresh_gateway(tmp_path / "a", fake, p2cfg)
    rep = verify_and_patch(lab_view, plan, gw, p2cfg, mode="clinical", depth="full")
    assert "critic" not in [c["role"] for c in fake.calls]
    assert rep["unverified"] == {"test:hba1c": ["bad_action_type"]}

    # 2. a fixable failure: the critic runs once, after the patch made verification pass
    plan = plan_of(item("test:hba1c", "repeat_test", "hba1c", [a1c], text="You have diabetes"),
                   item("test:alt", "repeat_test", "alt", [alt]))
    fake = FakeLLM()
    gw = fresh_gateway(tmp_path / "b", fake, p2cfg)
    rep = verify_and_patch(lab_view, plan, gw, p2cfg, mode="clinical", depth="full")
    assert [c["role"] for c in fake.calls] == ["patch", "critic"]
    assert rep["rounds"][-1] == [] and rep["critic"] == {"violations": []}
    # the critic sees the patched plan, not the failing one
    assert "You have diabetes" not in "\n".join(fake.calls[1]["blocks"])

    # 3. a clean plan: exactly one critic call
    plan = plan_of(item("test:alt", "repeat_test", "alt", [alt]))
    fake = FakeLLM()
    gw = fresh_gateway(tmp_path / "c", fake, p2cfg)
    verify_and_patch(lab_view, plan, gw, p2cfg, mode="clinical", depth="full")
    assert [c["role"] for c in fake.calls] == ["critic"]


def test_uncited_wellness_item_is_removed(mem_ctx, p2cfg):
    """A wellness statement without any citation is removed (found by the P2-15 eval on the fake quick pass)."""
    from datetime import datetime, timezone

    from act.llm_track.verify import Verifier, apply_removals
    from tests.part2.helpers import add_facts, draw, snapshot, view_of

    at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    add_facts(mem_ctx, "P-WU", [draw("d", "2026-10-02", [{"concept": "c.hba1c", "value": 5.2, "unit": "%"}])])
    view, _ = view_of(p2cfg, snapshot(mem_ctx, p2cfg, "P-WU", at))
    a = view.alias_of()[view.facts[0]["fact_id"]]
    plan = {"items": [], "hypotheses": [], "wellness": {
        "going_well": [{"text": "Results are in range", "cites": []}, {"text": "HbA1c is in range", "cites": [a]}],
        "watching": [], "work_on": []}}
    viol = Verifier(view, p2cfg, mode="wellness", depth="quick").verify(plan)
    assert {(v["item_id"], v["reason"]) for v in viol} == {("wellness:going_well:0", "uncited")}
    apply_removals(plan, viol)
    assert [w["text"] for w in plan["wellness"]["going_well"]] == ["HbA1c is in range"]


def test_invented_card_citation_is_kept_but_marked_unverified(lab_view, p2cfg, tmp_path):
    """Found on the first real (gemma3:4b) run: a panel item cited `card:hydration-benefits`, a card that does not
    exist. It must be caught as cite_unresolved, sent to patch, and if patch keeps it, stay in the plan marked
    unverified (Q11: nothing silently dropped; the clinician sees the flag)."""
    alt = alias(lab_view, "c.alt")
    invented = item("lifestyle:diet", "lifestyle", "diet", ["card:hydration-benefits"], retest=None)
    viol = Verifier(lab_view, p2cfg, mode="clinical", depth="full").verify(plan_of(copy.deepcopy(invented)))
    assert [(v["reason"], v["detail"]) for v in viol] == [("cite_unresolved", "card:hydration-benefits")]
    plan = plan_of(invented, item("test:alt", "repeat_test", "alt", [alt]))
    fake = FakeLLM({"rules": [{"match": {"role": "patch"}, "respond": {
        "replacements": [{"item_id": "lifestyle:diet", "cites": ["card:hydration-benefits"]}]}}]})
    gw, _ = gateway(tmp_path, fake, p2cfg)
    rep = verify_and_patch(lab_view, plan, gw, p2cfg, mode="clinical", depth="full")
    items = {it["item_id"]: it for it in plan["items"]}
    assert rep["unverified"] == {"lifestyle:diet": ["cite_unresolved"]}
    assert items["lifestyle:diet"]["unverified"] == ["cite_unresolved"] and "unverified" not in items["test:alt"]


# ----------------------------------------------------------------------------- PR-013: stale person text


def _referral_plan(view):
    from act.llm_track.person_text import template

    it = item("visit:genetic_counselling", "referral", "genetic_counselling", [alias(view, "c.hba1c")],
              priority="routine", retest=None, text=None)
    it["person_text"] = template(it)            # what the panel adjudicator writes for a referral
    return plan_of(it)


def _patch_to_no_action(view, with_text: str | None = None):
    rep = {"item_id": "visit:genetic_counselling", "action_type": "no_action", "target": "genetic_counselling",
           "priority": "routine", "retest_days": None, "why": "referral already on record",
           "cites": [alias(view, "c.hba1c")]}
    if with_text:
        rep["person_text"] = with_text
    return FakeLLM({"rules": [{"match": {"role": "patch"}, "respond": {"replacements": [rep]}}]})


def test_pr013_patch_that_changes_the_action_regenerates_the_person_text(lab_view, p2cfg, tmp_path):
    """Live SYN-002 on Groq (PR-012): a blocked referral was patched to no_action, but kept the referral's text."""
    plan = _referral_plan(lab_view)
    assert plan["items"][0]["person_text"] == "Your clinician suggests seeing a genetic counselling specialist."
    gw, _ = gateway(tmp_path, _patch_to_no_action(lab_view), p2cfg)
    rep = verify_and_patch(lab_view, plan, gw, p2cfg, mode="wellness", depth="small", run_critic=False)
    [it] = plan["items"]
    assert rep["patched"] == ["visit:genetic_counselling"] and rep["unverified"] == {}
    assert it["action_type"] == "no_action"
    assert it["person_text"] == "Nothing needs to be done about genetic counselling right now."
    assert it["family"] == p2cfg.family("no_action")
    assert it["item_id"] == it["key"] == "visit:genetic_counselling"          # ids stay stable
    assert "person_text regenerated after the action changed" in it["notes"]


def test_pr013_patch_that_writes_its_own_text_keeps_it(lab_view, p2cfg, tmp_path):
    plan = _referral_plan(lab_view)
    own = "Your counselling visit is already arranged; nothing more is needed now."
    gw, _ = gateway(tmp_path, _patch_to_no_action(lab_view, with_text=own), p2cfg)
    verify_and_patch(lab_view, plan, gw, p2cfg, mode="wellness", depth="small", run_critic=False)
    assert plan["items"][0]["person_text"] == own


def test_pr013_verifier_flags_text_left_from_another_action(lab_view, p2cfg):
    from act.llm_track.person_text import template

    v = Verifier(lab_view, p2cfg, mode="clinical", depth="full")
    cite = [alias(lab_view, "c.hba1c")]
    stale = item("x", "no_action", "genetic_counselling", cite, priority="routine", retest=None,
                 text="Your clinician suggests seeing a genetic counselling specialist.")
    own = item("y", "no_action", "genetic_counselling", cite, priority="routine", retest=None)
    own["person_text"] = template(own)
    written = item("z", "no_action", "genetic_counselling", cite, priority="routine", retest=None,
                   text="Your counselling visit is already arranged.")
    reasons = {(x["item_id"], x["reason"]) for x in v.verify(plan_of(stale, own, written))}
    assert ("x", "stale_person_text") in reasons
    assert not {r for r in reasons if r[0] in ("y", "z") and r[1] == "stale_person_text"}


def test_pr013_patch_that_echoes_the_old_text_is_regenerated_too(lab_view, p2cfg, tmp_path):
    """What the Groq patch model actually did: changed the action, returned the old referral text unchanged."""
    plan = _referral_plan(lab_view)
    echoed = plan["items"][0]["person_text"]
    gw, _ = gateway(tmp_path, _patch_to_no_action(lab_view, with_text=echoed), p2cfg)
    rep = verify_and_patch(lab_view, plan, gw, p2cfg, mode="wellness", depth="small", run_critic=False)
    assert plan["items"][0]["person_text"] == "Nothing needs to be done about genetic counselling right now."
    assert rep["unverified"] == {} and len(rep["rounds"]) == 2           # one patch call, no second round needed
