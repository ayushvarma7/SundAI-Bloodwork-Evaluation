"""P2-11 acceptance tests (C1-C6): consolidation is symmetric, drops nothing and labels every item by source.

Rule items are FiredRule wrappers around the RuleDefs in the fixture rules track (looked up by rule_id; the text is
never hard-coded here). C4 and C5 are property tests over 200 seeded random plans.
"""
from __future__ import annotations

import random
from collections import Counter
from datetime import datetime, timezone

import pytest

from act.consolidate import consolidate
from act.consolidate.classify import build_entry
from act.consolidate.match import components
from act.consolidate.normalize import CItem, panel_item, rule_item
from act.consolidate.render import doctor_view, person_view
from act.contracts import FiredRule

pytestmark = pytest.mark.unit

AT = datetime(2026, 10, 10, tzinfo=timezone.utc)
N_PLANS = 200


def rule(cfg, rule_id: str) -> dict:
    return next(r for r in cfg.rules if r["rule_id"] == rule_id)


def fired(cfg, rule_id: str) -> FiredRule:
    r = rule(cfg, rule_id)
    return FiredRule(rule=r, snapshot_id="s-test", evaluated_at=AT, inputs={}, urgent=r["priority"] == "urgent")


def pitem(cfg, at: str, target: str, retest, priority: str, iid: str | None = None, text: str | None = None) -> dict:
    key = f"{cfg.family(at)}:{cfg.normalize_target(target)}"
    return {"item_id": iid or key, "key": key, "action_type": at, "target": target, "target_detail": None,
            "priority": priority, "retest_days": retest, "why": "panel reason", "cites": ["f1"], "supports": [],
            "support": 3, "of": 5, "person_text": text or f"Panel text for {at} {target}."}


def run(cfg, rules: list[str], items: list[dict]):
    return consolidate(cfg, [fired(cfg, r) for r in rules], {"items": items, "hypotheses": [], "wellness": None},
                       run_id="r-c", pass_no=0)


def entry_with(plan, rule_id: str):
    return next(e for e in plan.entries if any(fr.rule["rule_id"] == rule_id for fr in e.rule_items))


# ----------------------------------------------------------------------------- C1-C3


def test_c1_dm_range_both_and_panel_repeat_hba1c_one_entry(p2cfg):
    r = rule(p2cfg, "DM_RANGE_BOTH")
    assert set(r["action_types"]) >= {"diagnostic_visit", "repeat_test"}
    assert {p2cfg.normalize_target(t) for t in r["tests"]} >= {"hba1c", "fasting_glucose", "*"}
    plan = run(p2cfg, ["DM_RANGE_BOTH"], [pitem(p2cfg, "repeat_test", "hba1c", 14, "high")])
    assert len(plan.entries) == 1
    e = plan.entries[0]
    assert e.label == "guideline+panel" and e.conflicts == []
    assert [fr.rule["rule_id"] for fr in e.rule_items] == ["DM_RANGE_BOTH"] and len(e.panel_items) == 1


def test_c2_panel_no_action_vs_alt_recheck_incompatible(p2cfg):
    plan = run(p2cfg, ["ALT_RECHECK_TEST"], [pitem(p2cfg, "no_action", "alt", None, rule(p2cfg, "ALT_RECHECK_TEST")["priority"])])
    assert len(plan.entries) == 1
    e = plan.entries[0]
    assert e.label == "tracks_disagree"
    assert {c["type"] for c in e.conflicts} == {"incompatible"}
    assert len(e.rule_items) == 1 and len(e.panel_items) == 1


def test_c3_same_family_and_target_different_interval_timing(p2cfg):
    r = rule(p2cfg, "ALT_RECHECK_TEST")
    assert r["retest_days"] == 14
    plan = run(p2cfg, ["ALT_RECHECK_TEST"], [pitem(p2cfg, "repeat_test", "alt", 84, r["priority"])])
    assert len(plan.entries) == 1
    e = plan.entries[0]
    assert e.label == "tracks_disagree"
    assert {c["type"] for c in e.conflicts} == {"timing"}


# ----------------------------------------------------------------------------- random plans (C4, C5)


def random_plan(cfg, rng: random.Random) -> tuple[list[str], list[dict]]:
    rule_ids = [r["rule_id"] for r in cfg.rules]
    rules = rng.sample(rule_ids, rng.randint(0, len(rule_ids)))
    targets = sorted({cfg.normalize_target(t) for r in cfg.rules for t in (r.get("tests") or []) if t != "*"}
                     | {"ferritin", "vitamin_d", "genetics_clinic", "training_load", "sleep"})
    types = list(cfg.ACTION_TYPES) + ["made_up_action"]  # an unknown-family type is never matched
    retests = list(cfg.RETEST_DAYS) + [None]
    items = []
    for i in range(rng.randint(0, 8)):
        at = rng.choice(types)
        items.append(pitem(cfg, at, rng.choice(targets), rng.choice(retests), rng.choice(cfg.PRIORITIES),
                           iid=f"p{i}"))
    return rules, items


def test_c4_nothing_dropped_property(p2cfg):
    rng = random.Random(20261129)
    for n in range(N_PLANS):
        rules, items = random_plan(p2cfg, rng)
        plan = run(p2cfg, rules, items)
        out_rules = [fr.rule["rule_id"] for e in plan.entries for fr in e.rule_items]
        out_items = [p["item_id"] for e in plan.entries for p in e.panel_items]
        assert Counter(out_rules) == Counter(rules), f"plan {n}: rule items in != out"
        assert Counter(out_items) == Counter(it["item_id"] for it in items), f"plan {n}: panel items in != out"
        for e in plan.entries:  # rule text is carried verbatim
            for fr in e.rule_items:
                assert fr.rule == rule(p2cfg, fr.rule["rule_id"])


SWAP_LABEL = {"guideline": "panel", "panel": "guideline", "guideline+panel": "guideline+panel",
              "tracks_disagree": "tracks_disagree"}


def swap_side(c: CItem) -> CItem:
    """Test-harness transform: the same item, as if the other track had proposed it. Only the side (and the type of
    the carried reference, which PlanEntry needs) changes; keys, priority and interval stay the same."""
    if c.side == "rule":
        ref = {"item_id": c.uid, "key": c.uid, "action_type": "swapped", "target": "swapped",
               "priority": c.priority, "retest_days": c.retest_days}
        side = "panel"
    else:
        r = {"rule_id": c.uid, "action_types": [], "tests": [], "priority": c.priority, "retest_days": c.retest_days,
             "action_text_doctor": "", "action_text_patient": ""}
        ref = FiredRule(rule=r, snapshot_id="s-test", evaluated_at=AT, inputs={}, urgent=c.priority == "urgent")
        side = "rule"
    return CItem(uid=c.uid, side=side, keys=set(c.keys), priority=c.priority, retest_days=c.retest_days, ref=ref,
                 families=set(c.families))


def shape(cfg, citems: list[CItem]) -> dict:
    """cluster (frozenset of uids) -> (label, multiset of (unordered pair, conflict type))."""
    out = {}
    for comp in components(citems, cfg.incompatible, cfg.unknown_family):
        e = build_entry(cfg, comp)
        conf = Counter((frozenset((c["a"], c["b"])), c["type"]) for c in e.conflicts)
        out[frozenset(m.uid for m in comp)] = (e.label, conf)
    return out


def test_c5_symmetry_property(p2cfg):
    """Swapping the source of every item (rule items become panel items and vice versa) keeps the clustering and the
    conflict types; the only change is the label guideline <-> panel. (A partial swap is not an invariant: matching
    is bipartite, so two items from the same track never link.)"""
    rng = random.Random(5150)
    disagree = both = 0
    for n in range(N_PLANS):
        rules, items = random_plan(p2cfg, rng)
        citems = [rule_item(p2cfg, fired(p2cfg, r)) for r in rules] + [panel_item(p2cfg, it) for it in items]
        a, b = shape(p2cfg, citems), shape(p2cfg, [swap_side(c) for c in citems])
        assert set(a) == set(b), f"plan {n}: clustering changed when sides were swapped"
        for cluster, (la, ca) in a.items():
            lb, cb = b[cluster]
            assert ca == cb, f"plan {n}: conflict types changed when sides were swapped"
            assert lb == SWAP_LABEL[la], f"plan {n}: label {la} -> {lb}"
            disagree += la == "tracks_disagree"
            both += la == "guideline+panel"
    assert disagree and both  # the random plans exercise matched and conflicting entries


def test_c5_full_swap_on_fixture_plans_same_conflict_types(p2cfg):
    """Swapping every item's side keeps clusters and conflict types exactly; labels map guideline <-> panel."""
    cases = [(["DM_RANGE_BOTH"], [pitem(p2cfg, "repeat_test", "hba1c", 14, "high")]),
             (["ALT_RECHECK_TEST"], [pitem(p2cfg, "no_action", "alt", None, "moderate")]),
             (["ALT_RECHECK_TEST"], [pitem(p2cfg, "repeat_test", "alt", 84, "moderate")]),
             (["LIPID_HIGH_TEST", "UNMAPPED_TEST"], [pitem(p2cfg, "monitor", "ferritin", 180, "routine")])]
    for rules, items in cases:
        citems = [rule_item(p2cfg, fired(p2cfg, r)) for r in rules] + [panel_item(p2cfg, it) for it in items]
        a, b = shape(p2cfg, citems), shape(p2cfg, [swap_side(c) for c in citems])
        assert set(a) == set(b)
        for k in a:
            assert a[k][1] == b[k][1] and b[k][0] == SWAP_LABEL[a[k][0]]


# ----------------------------------------------------------------------------- C6


def test_c6_person_view_of_rule_item_is_action_text_patient_verbatim(p2cfg):
    rids = ["DM_RANGE_A1C", "ALT_RECHECK_TEST", "LIPID_HIGH_TEST"]
    items = [pitem(p2cfg, "repeat_test", "hba1c", 84, "moderate", text="Repeat your HbA1c in about three months."),
             pitem(p2cfg, "no_action", "alt", None, "routine", text="Nothing needs to be done about ALT right now.")]
    plan = run(p2cfg, rids, items)
    pv = person_view(plan, p2cfg)
    texts = [x["text"] for x in pv["items"]]
    for rid in rids:
        expected = rule(p2cfg, rid)["action_text_patient"]
        hits = [t for t in texts if t.encode("utf-8") == expected.encode("utf-8")]
        assert len(hits) == 1, rid
    # doctor view shows action_text_doctor verbatim too
    dv = doctor_view(plan, p2cfg)
    shown = {r["rule_id"]: r["text"] for e in dv for r in e["rules"]}
    for rid in rids:
        assert shown[rid] == rule(p2cfg, rid)["action_text_doctor"]
    # the person never sees rule ids or doctor text
    joined = "\n".join(texts)
    for rid in rids:
        assert rid not in joined and rule(p2cfg, rid)["action_text_doctor"] not in joined
