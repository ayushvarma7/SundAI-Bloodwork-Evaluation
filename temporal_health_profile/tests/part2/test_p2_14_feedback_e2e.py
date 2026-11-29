"""P2-14 end-to-end acceptance tests E1-E7 (designdoc2 P2-14, section 6 R1/R4, 9.3), on the scripted fake model.

Every test drives the real Pipeline (trigger -> snapshot -> rules adapter -> LLM track -> consolidate -> loop ->
write-back) against an in-memory Part 1 workspace, then feeds a clinician review back through the write-back path
(Part 1 clinician_review mapper) and the review-side feedback sinks, and checks the next run.
"""
from __future__ import annotations

import csv
from datetime import timedelta

import pytest

from accum.models import FactKind, now_utc
from accum.part2_api import Part2API
from act.config_loader import load_config
from act.contracts import HypothesisDecision, ItemDecision, ReviewDecision
from act.feedback import writeback
from act.feedback.review_feedback import record_review
from act.feedback.rule_candidates import CandidateTracker, check_expr, draft_candidates
from act.feedback.vocab_registry import VocabRegistry
from act.llm.fake import FakeLLM
from act.pipeline import Pipeline
from act.rules_adapter.adapter import RulesAdapter
from act.scenarios import load_scenario, scenario_ids

from tests.part2.conftest import RULES_FIX, VARS_FIX
from tests.part2.helpers import add_facts, draw, fixture_cfg

pytestmark = pytest.mark.unit

INFERRED = {FactKind.HYPOTHESIS, FactKind.PLAN, FactKind.QUESTION}
HEDS = "hypermobile Ehlers-Danlos syndrome"


# ----------------------------------------------------------------------------- scripted doctors


def _draft(hypotheses=(), actions=(), needs=()):
    return {"draft_nonce": "${nonce}", "doctor_id": "${doctor_id}", "hypotheses": list(hypotheses),
            "actions": list(actions), "needs": list(needs), "blind_spots": [], "wellness": None}


def _heds(cites=("${f:c.beighton_score}", "${fs:c.hyperextensible_skin}")):
    return {"hid": "h1", "name": HEDS, "codes": {"hpo": ["HP:0001382"], "icd10": None}, "bucket": "consider",
            "for": list(cites), "against": [], "cant_miss": False, "why": "joint hypermobility with skin findings"}


def _need(field):
    return {"field": field, "kind": "reported", "description": field.replace("_", " "), "why": "needed to decide"}


def _action(action_type, target, cites, retest_days=365):
    return {"aid": "a1", "action_type": action_type, "target": target, "target_detail": None, "priority": "routine",
            "retest_days": retest_days, "why": "useful next step", "cites": list(cites), "supports": []}


def _script(**by_doctor):
    return {"rules": [{"match": {"role": "doctor", "doctor_id": d}, "respond": r} for d, r in by_doctor.items()]}


def _zebra_llm(**extra):
    return FakeLLM(_script(zebra_hunter=_draft([_heds()]), **extra))


def _pipe(ctx, tmp_path, llm, cfg=None, name="p2"):
    return Pipeline(ctx, cfg or fixture_cfg(), llm, workdir=tmp_path / name)


def _snap(out) -> dict:
    return out.snapshot.model_dump(mode="json")


def _plan(out) -> dict:
    return out.plan.model_dump(mode="json")


def _review(out, at, **kw) -> ReviewDecision:
    return ReviewDecision(run_id=out.run_id, reviewer_id="dr-e2e", decided_at=at, **kw)


def _core_block(llm, doctor_id, nth=-1) -> str:
    calls = [c for c in llm.calls if c["role"] == "doctor" and c["doctor_id"] == doctor_id]
    blocks = calls[nth]["blocks"]
    return next(b for b in blocks if isinstance(b, str) and b.startswith("CASE"))


# ----------------------------------------------------------------------------- E1


def test_e1_rule_out_shown_in_core_block_and_reraise_removed(mem_ctx, tmp_path):
    ctx, api = mem_ctx, Part2API(mem_ctx)
    s = load_scenario(ctx, "SYN-003")
    pid, t0 = s["person_id"], s["run_at"]
    llm = _zebra_llm()
    pipe = _pipe(ctx, tmp_path, llm)

    out1 = pipe.run(pid, valid_at=t0, known_at=t0)
    hyps = [h for h in _plan(out1)["hypotheses"] if h["name"] == HEDS]
    assert len(hyps) == 1 and hyps[0]["bucket"] == "consider" and len(hyps[0]["for"]) >= 2
    assert "RULED OUT by clinician: none" in _core_block(llm, "zebra_hunter")
    old_cites = {_snap(out1)["fact_alias"][a] for a in hyps[0]["for"]}

    decided = t0 + timedelta(days=1)
    res = writeback.submit_review(api, ctx, _review(out1, decided, hypotheses=[
        HypothesisDecision(hid=hyps[0]["hid"], decision="rule_out", reason="exam normal", reopen_after_days=180)]),
        _plan(out1), _snap(out1))
    ro_fact = next(f for f in ctx.factstore.versions(pid) if f.fact_id in res.facts_written
                   and f.concept_id == "c.condition")
    assert ro_fact.assertion == "absent" and ro_fact.attributes["ruled_out_by_clinician"] is True

    # the next run: the same zebra_hunter re-raises h1 citing only the old facts
    t1 = t0 + timedelta(days=2)
    out2 = pipe.run(pid, valid_at=t1, known_at=t1)
    alias = {v: k for k, v in _snap(out2)["fact_alias"].items()}[ro_fact.fact_id]
    core = _core_block(llm, "zebra_hunter")
    assert f"RULED OUT by clinician: {HEDS} ({alias}, {decided.date().isoformat()})" in core
    every_prompt = [c for c in llm.calls if c["role"] == "doctor" and c["pass_no"] == 0][-5:]
    assert all(f"RULED OUT by clinician: {HEDS}" in "\n".join(b for b in c["blocks"] if isinstance(b, str))
               for c in every_prompt)                     # the core block goes to every seated doctor

    # zebra's draft did contain it, with no citation newer than the rule-out ...
    zd = out2.track["drafts"]["zebra_hunter"]
    assert [h["name"] for h in zd["hypotheses"]] == [HEDS]
    assert {_snap(out2)["fact_alias"][a] for a in zd["hypotheses"][0]["for"]} == old_cites
    # ... and verification removed it in code
    ver = out2.track["panel_plan"]["verification"]
    reasons = [v for rnd in ver["rounds"] for v in rnd if v["reason"] == "reraise_without_new_evidence"]
    assert reasons and ro_fact.fact_id in reasons[0]["detail"]
    assert reasons[0]["item_id"] in ver["removed"]
    assert not [h for h in out2.track["panel_plan"]["hypotheses"] if h["name"] == HEDS]
    assert not [h for h in _plan(out2)["hypotheses"] if h["name"] == HEDS]


def test_e1_reraise_with_new_evidence_is_kept(mem_ctx, tmp_path):
    """Control for E1: a citation recorded after the rule-out lets the hypothesis back in."""
    ctx, api = mem_ctx, Part2API(mem_ctx)
    s = load_scenario(ctx, "SYN-003")
    pid, t0 = s["person_id"], s["run_at"]
    llm = FakeLLM(_script(zebra_hunter=_draft([_heds(("${f:c.beighton_score}", "${fs:c.hyperextensible_skin}",
                                                      "${fs:c.recurrent_shoulder_dislocation}"))])))
    pipe = _pipe(ctx, tmp_path, llm)
    out1 = pipe.run(pid, valid_at=t0, known_at=t0)
    h = next(h for h in _plan(out1)["hypotheses"] if h["name"] == HEDS)
    writeback.submit_review(api, ctx, _review(out1, t0 + timedelta(days=1), hypotheses=[
        HypothesisDecision(hid=h["hid"], decision="rule_out")]), _plan(out1), _snap(out1))
    t_new = (t0 + timedelta(days=3)).date().isoformat()
    add_facts(ctx, pid, [draw("new", t_new, [{"concept": "c.recurrent_shoulder_dislocation", "value": True}],
                              doc_type="clinic_note")])
    t1 = t0 + timedelta(days=5)
    out2 = pipe.run(pid, valid_at=t1, known_at=t1)
    assert [h["name"] for h in _plan(out2)["hypotheses"]] == [HEDS]
    ver = out2.track["panel_plan"]["verification"]
    assert not [v for rnd in ver["rounds"] for v in rnd if v["reason"] == "reraise_without_new_evidence"]


# ----------------------------------------------------------------------------- E2


def test_e2_hba1c_correction_supersedes_triggers_and_feeds_rules(mem_ctx, tmp_path):
    ctx, api = mem_ctx, Part2API(mem_ctx)
    pid = "P-E2"
    drawn = (now_utc() - timedelta(days=20)).date().isoformat()
    add_facts(ctx, pid, [draw("a1c", drawn, [{"concept": "c.hba1c", "value": 7.4, "unit": "%",
                                              "reference_range": "4.0-5.6 %"}])])
    pipe = _pipe(ctx, tmp_path, FakeLLM())
    t = now_utc()
    assert pipe.poll(t) == []                                       # quiet window not over yet
    (out1,) = pipe.poll(t + timedelta(seconds=121))                 # data-triggered first run
    assert out1.record.trigger.get("events")
    fired1 = {f.rule["rule_id"]: f for f in out1.rules.fired}
    assert "DM_RANGE_A1C" in fired1
    old = fired1["DM_RANGE_A1C"].inputs["hba1c"]
    assert old.value == pytest.approx(7.4, abs=0.01) and len(old.fact_ids) == 1
    old_id = old.fact_ids[0]

    res = writeback.submit_review(api, ctx, _review(out1, now_utc(), fact_corrections=[
        {"fact_id": old_id, "kind": "wrong_value", "correct_value": 5.4, "unit": "%"}]), _plan(out1), _snap(out1))
    # Part 1: the old fact is superseded (system-time close); a corrected fact replaces it
    assert old_id in res.facts_superseded
    versions = [f for f in ctx.factstore.versions(pid) if f.fact_id == old_id]
    assert versions and all(f.superseded_at is not None for f in versions)
    ev = [v.fact for v in ctx.views.evidence_view("as_known_at", pid, now_utc()) if v.fact.concept_id == "c.hba1c"]
    assert len(ev) == 1 and ev[0].attributes["corrects"] == old_id
    new_id = ev[0].fact_id

    # the correction triggers a new run (R4) ...
    t2 = now_utc()
    assert pipe.poll(t2) == []
    (out2,) = pipe.poll(t2 + timedelta(seconds=121))
    trig_events = set(out2.record.trigger["events"])
    sup = [e for e in api.poll_events(0) if e.type == "superseded_fact" and e.fact_id == old_id]
    assert sup and sup[0].event_id in trig_events
    # ... and the rules adapter uses the corrected value
    hb = out2.snapshot.variables["hba1c"]
    assert hb.value == pytest.approx(5.4, abs=0.01) and hb.fact_ids == [new_id]
    assert "DM_RANGE_A1C" not in {f.rule["rule_id"] for f in out2.rules.fired}
    again = RulesAdapter(pipe.cfg).run(out2.snapshot)
    assert [f.rule["rule_id"] for f in again.fired] == [f.rule["rule_id"] for f in out2.rules.fired]


# ----------------------------------------------------------------------------- E3


def test_e3_need_in_two_runs_activates_and_backfills(mem_ctx, tmp_path):
    ctx = mem_ctx
    s = load_scenario(ctx, "SYN-003")
    pid, t0 = s["person_id"], s["run_at"]
    fam, once = "family_joint_hypermobility", "occupational_lifting_history"
    llm1 = FakeLLM(_script(zebra_hunter=_draft(needs=[_need(fam)]), context=_draft(needs=[_need(once)])))
    pipe = _pipe(ctx, tmp_path, llm1)
    out1 = pipe.run(pid, valid_at=t0, known_at=t0)
    assert {n["field"] for n in out1.track["panel_plan"]["needs"]} == {fam, once}
    assert out1.needs_activated == []                               # one vote each: nothing activated yet

    pipe.llm = FakeLLM(_script(zebra_hunter=_draft(needs=[_need(fam)])))
    t1 = t0 + timedelta(days=30)
    out2 = pipe.run(pid, valid_at=t1, known_at=t1)
    assert [a["field"] for a in out2.needs_activated] == [fam]
    act = out2.needs_activated[0]
    concept = ctx.registry.get(act["concept_id"])
    assert concept is not None and concept.is_live
    assert act["backfill_status"] in ("done", "incomplete")         # the backfill job ran (synchronously, R3)
    jobs = ctx.jobs.execute("SELECT status FROM backfill_jobs WHERE concept_id=?", (act["concept_id"],)).fetchall()
    assert jobs and all(j[0] == "done" for j in jobs)
    bf = [e for e in Part2API(ctx).poll_events(0) if e.type == "backfill_done"
          and e.payload.get("concept_id") == act["concept_id"]]
    assert bf
    assert pipe.needs.activated(fam) is not None and pipe.needs.votes(fam) == 2

    # needed in one run only, no clinician request: not activated, not in the registry
    assert pipe.needs.activated(once) is None and pipe.needs.votes(once) == 1
    assert concept.concept_id in {c.concept_id for c in ctx.registry.active()}
    assert ctx.registry.find(fam.replace("_", " ")) is not None
    assert ctx.registry.find(once.replace("_", " ")) is None and ctx.registry.find(once) is None

    # a clinician request activates a single-run field at once (FB6 governance)
    t2 = t1 + timedelta(days=1)
    record_review(_review(out2, t2, field_requests=[{"field": once, "why": "ask about lifting at work"}]),
                  _plan(out2), _snap(out2), needs=pipe.needs)
    got = pipe.needs.activate_due(Part2API(ctx), 2, wait_seconds=30, patients=[pid])
    assert [g["field"] for g in got] == [once]


# ----------------------------------------------------------------------------- E4


def test_e4_clinician_added_target_proposed_then_accepted_by_next_run(mem_ctx, tmp_path):
    ctx = mem_ctx
    reg = VocabRegistry(tmp_path / "vocab.sqlite")
    cfg1 = load_config(rules_dir=RULES_FIX, variables_path=VARS_FIX, vocab_registry=reg)
    assert "vitamin_b12" not in cfg1.alias_index
    s = load_scenario(ctx, "SYN-003")
    pid, t0 = s["person_id"], s["run_at"]
    pipe = _pipe(ctx, tmp_path, _zebra_llm(), cfg=cfg1)
    out1 = pipe.run(pid, valid_at=t0, known_at=t0)

    added = {"action_type": "order_test", "target": "vitamin_b12", "priority": "routine",
             "why": "neuropathic symptoms; check B12"}
    rec = record_review(_review(out1, t0 + timedelta(days=1), added_actions=[added]), _plan(out1), _snap(out1),
                        cfg=cfg1, vocab=reg)
    assert len(rec["vocab_proposals"]) == 1
    prop = [p for p in reg.open() if p["kind"] == "target_alias"]
    assert [p["value"] for p in prop] == ["vitamin_b12"] and prop[0]["source"] == "clinician:dr-e2e"
    # not active before a reviewer approves it
    assert "vitamin_b12" not in load_config(rules_dir=RULES_FIX, variables_path=VARS_FIX,
                                            vocab_registry=reg).alias_index
    reg.approve(prop[0]["proposal_id"], "vocab-reviewer")

    cfg2 = load_config(rules_dir=RULES_FIX, variables_path=VARS_FIX, vocab_registry=reg)
    assert cfg2.alias_index["vitamin_b12"] == "vitamin_b12" and "vitamin_b12" in cfg2.target_aliases
    b12 = _action("order_test", "vitamin_b12", ["${f:c.beighton_score}"])
    llm2 = FakeLLM(_script(zebra_hunter=_draft(actions=[b12])))
    pipe2 = _pipe(ctx, tmp_path, llm2, cfg=cfg2, name="p2b")
    t1 = t0 + timedelta(days=3)
    out2 = pipe2.run(pid, valid_at=t1, known_at=t1)
    import jsonschema
    zebra_draft = out2.track["drafts"]["zebra_hunter"]
    jsonschema.validate(zebra_draft, cfg2.draft_schema)              # the next run's draft schema accepts it
    assert [a["target"] for a in zebra_draft["actions"]] == ["vitamin_b12"]
    items = [i for i in out2.track["panel_plan"]["items"] if i["target"] == "vitamin_b12"]
    assert items and items[0]["key"].endswith(":vitamin_b12")
    assert not [v for rnd in out2.track["panel_plan"]["verification"]["rounds"] for v in rnd
                if v["item_id"] == items[0]["item_id"]]
    # the approved proposal is not proposed again
    assert record_review(_review(out2, t1, added_actions=[added]), _plan(out2), _snap(out2), cfg=cfg2,
                         vocab=reg)["vocab_proposals"] == []


# ----------------------------------------------------------------------------- E5


def test_e5_accepted_panel_item_becomes_checked_candidate_rule(mem_ctx, tmp_path):
    ctx = mem_ctx
    cfg = fixture_cfg()
    tracker = CandidateTracker(tmp_path / "cand.sqlite")
    vit_d = _action("order_test", "vitamin_d", ["${f:c.beighton_score}"])
    ferr = dict(_action("order_test", "ferritin", ["${fs:c.bruising_susceptibility}"], 180), aid="a2")
    llm = FakeLLM(_script(zebra_hunter=_draft(actions=[vit_d, ferr])))
    pipe = _pipe(ctx, tmp_path, llm, cfg=cfg)
    for i in range(3):
        s = load_scenario(ctx, "SYN-003", patient_id=f"E5-{i}")
        out = pipe.run(s["person_id"], valid_at=s["run_at"], known_at=s["run_at"])
        plan = _plan(out)
        panel_only = {e["panel_items"][0]["target"]: e for e in plan["entries"]
                      if e["label"] == "panel" and not e["rule_items"] and e["panel_items"]}
        assert {"vitamin_d", "ferritin"} <= set(panel_only)
        rec = record_review(_review(out, s["run_at"] + timedelta(days=1), items=[
            ItemDecision(entry_id=e["entry_id"], decision="accept") for e in panel_only.values()]),
            plan, _snap(out), candidates=tracker)
        assert {"test:vitamin_d", "test:ferritin"} <= set(rec["candidates"])
    cands = {c["key"]: c for c in tracker.candidates(3)}
    assert set(cands) == {"test:vitamin_d", "test:ferritin"} and cands["test:vitamin_d"]["runs"] == 3
    assert cands["test:vitamin_d"]["cites_concepts"] == ["c.beighton_score"]
    assert tracker.candidates(4) == []                              # below min_candidate_support: nothing

    drafter = FakeLLM({"rules": [
        {"match": {"role": "rule_candidate", "prompt_contains": "target vitamin_d"},
         "respond": {"trigger_expr": "missing(hba1c) and present(ldl)", "why": "panel pattern"}},
        {"match": {"role": "rule_candidate", "prompt_contains": "target ferritin"},
         "respond": {"trigger_expr": "sqrt(hba1c) > 2", "why": "uses a disallowed function"}}]})
    exported, rejected = draft_candidates(tracker, cfg, drafter, 3, "2026-11-29", store_dir=tmp_path / "exp")
    assert [r["tests"] for r in exported] == ["vitamin_d"]
    assert [r["key"] for r in rejected] == ["test:ferritin"] and "checker" in rejected[0]["reason"]
    assert check_expr(cfg, "sqrt(hba1c) > 2")[0] is False
    with pytest.raises(cfg.binding.check_error):
        cfg.binding.check("sqrt(hba1c) > 2")

    with open(tmp_path / "exp" / "2026-11-29" / "candidate_rules.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1 and "sqrt" not in rows[0]["trigger_expr"]
    cfg.binding.check(rows[0]["trigger_expr"])                      # passes the rules team's checker
    assert rows[0]["team_judgment"] == "true" and rows[0]["source"] == "panel candidate; needs guideline source"
    # round trip through the rules team's own loader on a scratch copy of the table
    import shutil
    d = tmp_path / "rules_copy"
    shutil.copytree(RULES_FIX, d)
    with open(tmp_path / "exp" / "2026-11-29" / "candidate_action_vocab.csv", newline="") as f:
        vocab = list(csv.DictReader(f))
    for name, row in (("rule_table.csv", rows[0]), ("action_vocab.csv", vocab[0])):
        with open(d / name, "a", newline="") as f:
            csv.DictWriter(f, fieldnames=list(row)).writerow(row)
    loaded = {r.rule_id: r for r in cfg.binding.load(d)}
    assert loaded[rows[0]["rule_id"]].tests == ("vitamin_d",)
    # never loaded automatically: the live rule set is unchanged
    assert rows[0]["rule_id"] not in {r.rule_id for r in cfg.binding.load(RULES_FIX)}


# ----------------------------------------------------------------------------- E6


def test_e6_written_back_inferred_never_reaches_evidence(mem_ctx, tmp_path):
    ctx, api = mem_ctx, Part2API(mem_ctx)
    s = load_scenario(ctx, "SYN-003")
    pid = s["person_id"]
    llm = FakeLLM(_script(zebra_hunter=_draft([_heds()], actions=[
        _action("order_test", "vitamin_d", ["${f:c.beighton_score}"]),
        dict(_action("ask_patient", "family_history", ["${f:c.beighton_score}"], None), aid="a2")])))
    pipe = _pipe(ctx, tmp_path, llm)
    out1 = pipe.run(pid)                                          # known_at = now: write-backs are visible to run 2
    written = set(out1.written)
    kinds = {f.fact_id: f.kind for f in ctx.factstore.versions(pid) if f.fact_id in written}
    assert {FactKind.HYPOTHESIS, FactKind.PLAN} <= set(kinds.values())
    plan1 = _plan(out1)
    h = plan1["hypotheses"][0]
    res = writeback.submit_review(api, ctx, _review(out1, now_utc(), items=[
        ItemDecision(entry_id=e["entry_id"], decision="accept") for e in plan1["entries"]],
        hypotheses=[HypothesisDecision(hid=h["hid"], decision="keep_open")]), plan1, _snap(out1))
    # FB2 writes human facts only
    review_kinds = {f.kind for f in ctx.factstore.versions(pid) if f.fact_id in res.facts_written}
    assert review_kinds and not (review_kinds & INFERRED)
    out2 = pipe.run(pid)
    out3 = pipe.run(pid, focus="anything new?")

    inferred_ids = {f.fact_id for f in ctx.factstore.versions(pid) if f.kind in INFERRED}
    assert written <= inferred_ids and set(out2.written) <= inferred_ids
    ev = ctx.views.evidence_view("as_known_at", pid, now_utc())
    assert not inferred_ids & {v.fact.fact_id for v in ev}
    assert FactKind.CLINICIAN_ASSESSMENT in {v.fact.kind for v in ev}         # human review facts are evidence
    for out in (out2, out3):
        for sid in out.record.snapshots:
            body = pipe.store.snapshot(sid)
            assert body is not None
            assert not inferred_ids & {v["fact"]["fact_id"] for v in body["slice"]["facts"]}
        assert not inferred_ids & set(out.snapshot.fact_alias.values())
        for v in out.snapshot.variables.values():
            assert not inferred_ids & set(v.fact_ids)
    # and never in any prompt the doctors saw
    for c in llm.calls:
        manifest = c["meta"].get("manifest_facts") or {}
        assert not inferred_ids & {x.get("fact_id") for x in manifest.values()}
        text = "\n".join(b for b in c["blocks"] if isinstance(b, str))
        assert not any(fid in text for fid in inferred_ids)


# ----------------------------------------------------------------------------- E7


def test_e7_self_trigger_audit_20_runs(mem_ctx, tmp_path):
    ctx, api = mem_ctx, Part2API(mem_ctx)
    sids = scenario_ids()
    persons = {}
    for i in range(20):
        sid = sids[i % len(sids)]
        s = load_scenario(ctx, sid, patient_id=f"E7-{i:02d}-{sid}")
        persons[s["person_id"]] = s
    llm = FakeLLM(_script(zebra_hunter=_draft([_heds(("${fs:c.beighton_score}", "${fs:c.hyperextensible_skin}"))])))
    pipe = _pipe(ctx, tmp_path, llm)
    t = now_utc()
    assert pipe.trigger.poll(t) == []
    reqs = pipe.trigger.poll(t + timedelta(seconds=121))
    assert sorted(r.person_id for r in reqs) == sorted(persons)          # one data-triggered run per person
    own: dict[str, set[str]] = {}
    outs = []
    for r in reqs:
        before = ctx.outbox.last_id()
        out = pipe.run_request(r, valid_at=persons[r.person_id]["run_at"])
        plan = _plan(out)
        dec = _review(out, now_utc(), items=[ItemDecision(entry_id=e["entry_id"], decision="accept")
                                             for e in plan["entries"]],
                      hypotheses=[HypothesisDecision(hid=h["hid"], decision="rule_out") for h in plan["hypotheses"]])
        writeback.submit_review(api, ctx, dec, plan, _snap(out))
        own[r.person_id] = {e.event_id for e in api.poll_events(before) if e.patient_id == r.person_id}
        outs.append(out)
    assert len(outs) == 20
    assert sum(len(o.written) for o in outs) > 0                       # FB1 wrote something
    assert any(_plan(o)["hypotheses"] for o in outs)                    # and FB2/FB3 decided on hypotheses
    assert sum(len(v) for v in own.values()) >= 20                   # plenty of write-back events to audit

    later = pipe.trigger.poll(t + timedelta(seconds=300)) + pipe.trigger.poll(t + timedelta(seconds=900))
    assert later == [], [(r.person_id, r.trigger) for r in later]
    ignored = {x["event_id"]: x["why"] for x in pipe.trigger.ignored}
    for pid, evs in own.items():
        for eid in evs:
            assert eid in ignored, f"{pid}: own write-back event {eid} was not filtered"
    whys = set(ignored.values())
    assert any("no self-trigger" in w for w in whys) and any("decision-only" in w for w in whys)
