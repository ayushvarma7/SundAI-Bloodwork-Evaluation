"""P2-8 acceptance tests (G1-G6): digest in code, panel adjudicator on disputed items only, test ranking.

All on the scripted fake model (designdoc2 10.3): zero tokens, deterministic.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import jsonschema
import pytest

from act.llm.fake import FakeLLM
from act.llm_track import digest as dg
from act.llm_track import panel_adjudicator as padj
from act.llm_track import ranking
from act.llm_track.person_text import template
from tests.part2.helpers import add_facts, draw, gateway, snapshot, view_of

pytestmark = pytest.mark.unit

AT = datetime(2026, 10, 10, tzinfo=timezone.utc)


class TierFake(FakeLLM):
    """The scripted fake, also remembering each request's tier (the fake records role and prompt, not tier)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.tiers: list[tuple[str, str]] = []

    def call(self, req):
        self.tiers.append((req.role, req.tier))
        return super().call(req)


# ----------------------------------------------------------------------------- fixtures


@pytest.fixture()
def cfg(p2cfg):
    return p2cfg


@pytest.fixture()
def view(mem_ctx, cfg):
    add_facts(mem_ctx, "P-G", [
        draw("d1", "2026-04-02", [{"concept": "c.hba1c", "value": 6.0, "unit": "%"},
                                  {"concept": "c.ferritin", "value": 90, "unit": "ng/mL"}]),
        draw("d2", "2026-10-02", [{"concept": "c.hba1c", "value": 6.3, "unit": "%"},
                                  {"concept": "c.ferritin", "value": 88, "unit": "ng/mL"}]),
    ])
    v, _ = view_of(cfg, snapshot(mem_ctx, cfg, "P-G", AT))
    return v


def alias(view, concept: str) -> str:
    """The newest fact alias of a concept in the LLM view."""
    by_id = {f["fact_id"]: f for f in view.facts}
    hits = sorted((by_id[fid]["valid_from"], a) for a, fid in view.fact_alias.items()
                  if by_id[fid]["concept_id"] == concept)
    return hits[-1][1]


def seats(cfg, n: int = 5) -> list[str]:
    ids = sorted(cfg.doctors)
    assert len(ids) >= n
    return ids[:n]


def action(aid, at, target, priority, retest, cites, why="reason"):
    return {"aid": aid, "action_type": at, "target": target, "target_detail": None, "priority": priority,
            "retest_days": retest, "why": why, "cites": list(cites), "supports": []}


def hypothesis(hid, name, bucket, fors, cant_miss=False):
    return {"hid": hid, "name": name, "codes": {"hpo": [], "icd10": None}, "bucket": bucket, "for": list(fors),
            "against": [], "cant_miss": cant_miss, "why": "pattern in the cited facts"}


def draft(cfg, doctor_id: str, nonce: str, actions=(), hypotheses=(), needs=(), mode="clinical") -> dict:
    d = {"draft_nonce": nonce, "doctor_id": doctor_id, "hypotheses": list(hypotheses), "actions": list(actions),
         "needs": list(needs), "blind_spots": [],
         "wellness": {"going_well": [], "watching": [], "work_on": []} if mode in ("wellness", "mixed") else None}
    jsonschema.validate(d, cfg.draft_schema)  # the fake drafts are real DoctorDrafts
    return d


def with_mode(cfg, mode: str):
    cfg.loop = {**cfg.loop, "person_text_mode": mode}
    return cfg


def by_key(items):
    return {x["key"]: x for x in items}


# ----------------------------------------------------------------------------- G1


def test_g1_unanimous_item_kept_not_adjudicated_zero_tokens(cfg, view, tmp_path):
    with_mode(cfg, "template")
    a1c = alias(view, "c.hba1c")
    drafts = [draft(cfg, d, f"n{i}x", actions=[action("a1", "repeat_test", "hba1c", "moderate", 84, [a1c])])
              for i, d in enumerate(seats(cfg))]
    digest = dg.build_digest(cfg, drafts)
    it = by_key([{"key": i.key, "obj": i} for i in digest])["test:hba1c"]["obj"]
    assert (it.support, it.of, it.disputed) == (5, 5, False)

    fake = TierFake()
    gw, store = gateway(tmp_path, fake, cfg)
    out = padj.adjudicate(view, digest, gw, cfg, mode="clinical", seed=1)
    kept = by_key(out["items"])["test:hba1c"]
    assert (kept["action_type"], kept["priority"], kept["retest_days"]) == ("repeat_test", "moderate", 84)
    assert kept["support"] == 5
    assert out["adjudicator_input"] == []
    # costs zero tokens: no call at all, nothing charged, nothing logged
    assert fake.calls == [] and store.calls() == []
    used = gw.budget.snapshot()["used"]
    assert used["calls"] == 0 and used["input_tokens"] == 0 and used["output_tokens"] == 0
    assert kept["person_text"] == template(kept)


# ----------------------------------------------------------------------------- G2


def test_g2_split_item_in_adjudicator_input_agreed_items_not(cfg, view, tmp_path):
    a1c, fer = alias(view, "c.hba1c"), alias(view, "c.ferritin")
    docs = seats(cfg)
    drafts = []
    for i, d in enumerate(docs):
        acts = [action("a1", "repeat_test", "hba1c", "moderate", 84, [a1c])]
        if i < 2:
            acts.append(action("a2", "order_test", "ferritin", "routine", 180, [fer]))
        drafts.append(draft(cfg, d, f"nonce{i}q", actions=acts))
    digest = {i.key: i for i in dg.build_digest(cfg, drafts)}
    assert digest["test:ferritin"].support == 2 and digest["test:ferritin"].disputed
    assert not digest["test:hba1c"].disputed

    fake = FakeLLM()
    gw, _ = gateway(tmp_path, fake, cfg)
    out = padj.adjudicate(view, list(digest.values()), gw, cfg, mode="clinical", seed=3)
    adj = [c for c in fake.calls if c["role"] == "panel_adjudicator"]
    assert len(adj) == 1
    assert [d["key"] for d in adj[0]["meta"]["disputed"]] == ["test:ferritin"]
    assert [p["key"] for p in out["adjudicator_input"]] == ["test:ferritin"]
    disputed_block = adj[0]["blocks"][1]
    assert disputed_block.startswith("DISPUTED ITEMS")
    assert "test:ferritin" in disputed_block and "test:hba1c" not in disputed_block
    # the split item's variant carries the cited fact's content, not only its id
    assert any("ferritin" in line.lower() for line in adj[0]["meta"]["disputed"][0]["variants"][0]["cited_facts"])
    # the agreed item is still in the final plan with its own variant
    assert by_key(out["items"])["test:hba1c"]["retest_days"] == 84


# ----------------------------------------------------------------------------- G3


def test_g3_cant_miss_survives_adjudicator_drop(cfg, view, tmp_path):
    a1c = alias(view, "c.hba1c")
    docs = seats(cfg)
    drafts = []
    for i, d in enumerate(docs):
        hyps = []
        if i == 0:
            hyps.append(hypothesis("h1", "early pancreatic exocrine disease", "consider", [a1c], cant_miss=True))
        if i == 1:
            hyps.append(hypothesis("h1", "stress hyperglycaemia", "possible", [a1c]))  # split, not can't-miss
        drafts.append(draft(cfg, d, f"nn{i}zz", actions=[action("a1", "repeat_test", "hba1c", "moderate", 84, [a1c])],
                            hypotheses=hyps))
    digest = dg.build_digest(cfg, drafts)
    cm = next(i for i in digest if i.key == "hyp:early_pancreatic_exocrine_disease")
    assert cm.support == 1 and cm.cant_miss and cm.disputed

    fake = FakeLLM({"rules": [{"match": {"role": "panel_adjudicator"}, "behavior": "drop_all"}]})
    gw, _ = gateway(tmp_path, fake, cfg)
    out = padj.adjudicate(view, digest, gw, cfg, mode="clinical", seed=7)
    adj = [c for c in fake.calls if c["role"] == "panel_adjudicator"]
    assert len(adj) == 1
    decisions = json.loads(adj[0]["response"])["decisions"]
    assert {d["key"]: d["choose"] for d in decisions}["hyp:early_pancreatic_exocrine_disease"] == "drop"

    hyps = by_key(out["hypotheses"])
    assert "hyp:early_pancreatic_exocrine_disease" in hyps, "code must refuse to drop a cited can't-miss hypothesis"
    assert hyps["hyp:early_pancreatic_exocrine_disease"]["bucket"] in dg.BUCKET_ORDER  # at least `consider`
    assert hyps["hyp:early_pancreatic_exocrine_disease"]["cant_miss"] is True
    assert any(n["key"] == "hyp:early_pancreatic_exocrine_disease" and "refused" in n["how"] for n in out["notes"])
    # control: the adjudicator's drop does apply to an ordinary split hypothesis
    assert "hyp:stress_hyperglycaemia" not in hyps


def test_g3_cant_miss_without_cited_support_is_not_protected(cfg, view, tmp_path):
    a1c = alias(view, "c.hba1c")
    drafts = [draft(cfg, d, f"q{i}w", actions=[action("a1", "repeat_test", "hba1c", "moderate", 84, [a1c])],
                    hypotheses=[hypothesis("h1", "rare thing", "consider", [], cant_miss=True)] if i == 0 else [])
              for i, d in enumerate(seats(cfg))]
    fake = FakeLLM({"rules": [{"match": {"role": "panel_adjudicator"}, "behavior": "drop_all"}]})
    gw, _ = gateway(tmp_path, fake, cfg)
    out = padj.adjudicate(view, dg.build_digest(cfg, drafts), gw, cfg, mode="clinical", seed=7)
    assert "hyp:rare_thing" not in by_key(out["hypotheses"])


# ----------------------------------------------------------------------------- G4


def _g4_drafts(cfg, view):
    a1c = alias(view, "c.hba1c")
    variants = [("repeat_test", "high", 14), ("repeat_test", "moderate", 30), ("repeat_test", "routine", 84),
                ("order_test", "moderate", 180), ("repeat_test", "high", 21)]
    return [draft(cfg, d, f"secret{i}nonce", actions=[action("a1", at, "hba1c", p, rd, [a1c], why=f"variant {i}")])
            for i, (d, (at, p, rd)) in enumerate(zip(seats(cfg), variants))]


def test_g4_no_doctor_ids_or_nonces_and_seeded_variant_order(cfg, view, tmp_path):
    drafts = _g4_drafts(cfg, view)
    digest = dg.build_digest(cfg, drafts)
    assert next(i for i in digest if i.key == "test:hba1c").disputed

    orders = []
    for seed in (1, 2):
        fake = FakeLLM()
        (tmp_path / f"s{seed}").mkdir()
        gw, _ = gateway(tmp_path / f"s{seed}", fake, cfg)
        padj.adjudicate(view, digest, gw, cfg, mode="clinical", seed=seed)
        adj = [c for c in fake.calls if c["role"] == "panel_adjudicator"]
        assert len(adj) == 1
        call = adj[0]
        text = call["system"] + "\n".join(call["blocks"]) + json.dumps(call["meta"], default=str)
        for d in drafts:
            assert d["doctor_id"] not in text, f"doctor id {d['doctor_id']} leaked to the adjudicator"
            assert d["draft_nonce"] not in text, "draft nonce leaked to the adjudicator"
        for p in call["meta"]["disputed"]:
            assert [v["label"] for v in p["variants"]] == [f"V{i}" for i in range(1, len(p["variants"]) + 1)]
        v = call["meta"]["disputed"][0]["variants"]
        orders.append([(x["action_type"], x["priority"], x["retest_days"]) for x in v])
    assert sorted(orders[0]) == sorted(orders[1])
    assert orders[0] != orders[1], "variant order must depend on the seed"


# ----------------------------------------------------------------------------- G5


def test_g5_ranking_prefers_discriminating_then_cheaper(cfg):
    hyps = [{"hid": "h1", "name": "iron deficiency", "bucket": "possible"},
            {"hid": "h2", "name": "inflammation", "bucket": "possible"}]  # 0.5 / 0.5 after normalisation
    table = [
        {"test_key": "uncertain_test", "given": [{"hid": "h1", "label": "uncertain"}, {"hid": "h2", "label": "uncertain"}]},
        {"test_key": "ferritin", "given": [{"hid": "h1", "label": "positive_likely"}, {"hid": "h2", "label": "negative_likely"}]},
    ]
    r = ranking.rank(hyps, table, cfg.test_costs)
    assert [x["test_key"] for x in r] == ["ferritin", "uncertain_test"]
    assert r[0]["rank"] == 1 and r[0]["info_gain"] > 0 and r[1]["info_gain"] == 0
    assert "iron deficiency" in r[0]["reason"] and "inflammation" in r[0]["reason"]

    # a zero-cost question with the same discrimination ranks above a costly test
    same = [{"hid": "h1", "label": "positive_likely"}, {"hid": "h2", "label": "negative_likely"}]
    costly = max(cfg.test_costs["tests"], key=lambda k: (cfg.test_costs["tests"][k]["cost_tier"], k))
    assert cfg.test_costs["tests"][costly]["cost_tier"] > 0
    r2 = ranking.rank(hyps, [{"test_key": costly, "given": same}, {"test_key": "ask_patient", "given": same}],
                      cfg.test_costs)
    assert [x["test_key"] for x in r2] == ["ask_patient", costly]
    assert r2[0]["info_gain"] == r2[1]["info_gain"] and r2[0]["score"] > r2[1]["score"]


def test_g5_ranking_reads_digest_style_keys(cfg):
    """Likelihood rows use the plan's item keys (family:target); a question to the person costs 0."""
    hyps = [{"hid": "h1", "name": "a", "bucket": "likely"}, {"hid": "h2", "name": "b", "bucket": "likely"}]
    same = [{"hid": "h1", "label": "positive_likely"}, {"hid": "h2", "label": "negative_likely"}]
    r = ranking.rank(hyps, [{"test_key": "visit:genetics_clinic", "given": same},
                            {"test_key": "test:hba1c", "given": same},
                            {"test_key": "question:family_joint_hypermobility", "given": same}], cfg.test_costs)
    assert [x["test_key"] for x in r] == ["question:family_joint_hypermobility", "test:hba1c", "visit:genetics_clinic"]
    score = {x["test_key"]: x["score"] for x in r}
    plain = {x["test_key"]: x["score"] for x in ranking.rank(
        hyps, [{"test_key": k, "given": same} for k in ("ask_patient", "hba1c", "genetics_clinic")], cfg.test_costs)}
    # the family prefix is ignored for the cost lookup: same cost as the bare test name
    assert score["question:family_joint_hypermobility"] == plain["ask_patient"]
    assert score["test:hba1c"] == plain["hba1c"]
    assert score["visit:genetics_clinic"] == plain["genetics_clinic"]
    assert plain["ask_patient"] > plain["hba1c"] > plain["genetics_clinic"]


# ----------------------------------------------------------------------------- G6


def test_g6_no_disputes_no_adjudicator_call_small_call_writes_text(cfg, view, tmp_path):
    with_mode(cfg, "llm")
    a1c = alias(view, "c.hba1c")
    drafts = [draft(cfg, d, f"z{i}z", actions=[action("a1", "repeat_test", "hba1c", "moderate", 84, [a1c])],
                    hypotheses=[hypothesis("h1", "prediabetes", "possible", [a1c])])
              for i, d in enumerate(seats(cfg))]
    digest = dg.build_digest(cfg, drafts)
    assert not any(i.disputed for i in digest)
    fake = TierFake({"rules": [{"match": {"role": "person_text"}, "respond": {
        "decisions": [],
        "person_text": [{"key": "test:hba1c", "text": "Repeat your HbA1c in about three months to see the trend."}],
        "test_likelihoods": [{"test_key": "test:hba1c", "given": [{"hid": "hyp:prediabetes", "label": "positive_likely"}]}],
    }}]})
    gw, _ = gateway(tmp_path, fake, cfg)
    out = padj.adjudicate(view, digest, gw, cfg, mode="clinical", seed=1)
    assert [c["role"] for c in fake.calls] == ["person_text"]
    assert "panel_adjudicator" not in [r for r, _ in fake.tiers]
    assert fake.tiers == [("person_text", "cheap")]  # a smaller call than the adjudicator tier
    item = by_key(out["items"])["test:hba1c"]
    assert item["person_text"] == "Repeat your HbA1c in about three months to see the trend."
    assert item["person_text_source"] == "llm"
    assert out["test_likelihoods"][0]["test_key"] == "test:hba1c"


def test_g6_no_disputes_template_mode_makes_no_call(cfg, view, tmp_path):
    with_mode(cfg, "template")
    a1c = alias(view, "c.hba1c")
    drafts = [draft(cfg, d, f"t{i}t", actions=[action("a1", "repeat_test", "hba1c", "moderate", 84, [a1c])])
              for i, d in enumerate(seats(cfg))]
    fake = FakeLLM()
    gw, _ = gateway(tmp_path, fake, cfg)
    out = padj.adjudicate(view, dg.build_digest(cfg, drafts), gw, cfg, mode="clinical", seed=1)
    assert fake.calls == []
    item = by_key(out["items"])["test:hba1c"]
    assert item["person_text"] == template(item) and item["person_text_source"] == "template"
    assert len(item["person_text"].split()) <= 30


@pytest.mark.unit
def test_hypothesis_names_differing_only_by_an_abbreviation_merge():
    """Found on the first real (Gemini) SYN-003 run: two doctors' "Hypermobile Ehlers-Danlos Syndrome" and
    "Hypermobile Ehlers-Danlos syndrome (hEDS)" stayed two hypotheses, splitting the doctors' support."""
    a = {"name": "Hypermobile Ehlers-Danlos Syndrome", "codes": {}}
    b = {"name": "Hypermobile Ehlers-Danlos syndrome (hEDS)", "codes": {}}
    assert dg.hyp_key(a) == dg.hyp_key(b) == "hyp:hypermobile_ehlers_danlos_syndrome"
    # different conditions stay apart; a name that is only a parenthetical keeps its text
    assert dg.hyp_key({"name": "Vascular Ehlers-Danlos syndrome (vEDS)"}) != dg.hyp_key(a)
    assert dg.norm_name("(hEDS)") == "heds"
    # a code still wins over the name
    assert dg.hyp_key({"name": "anything (x)", "codes": {"icd10": "q79.6"}}) == "hyp:icd10:Q79.6"
