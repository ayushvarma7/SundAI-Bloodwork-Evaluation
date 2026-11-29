"""P2-4 acceptance tests (designdoc2): trigger batching and filters, snapshot determinism, budget degradation and
the run record. All on the scripted fake model and the in-memory fact store."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import yaml

from accum.factory import build_fact
from accum.part2_api import Part2API
from accum.pipeline import commit
from act.contracts import HypothesisDecision, ItemDecision, ReviewDecision
from act.feedback import writeback
from act.llm.client import estimate_tokens
from act.llm.fake import FakeLLM
from act.pipeline import Pipeline
from act.run.record import RunStore
from act.run.trigger import Trigger
from act.scenarios import load_scenario

from tests.part2.helpers import add_facts, copy_config, draw, fixture_cfg, scenario_snapshot, snapshot

pytestmark = pytest.mark.unit

T0 = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
PID = "TRIG-1"

# 40 distinct lab concepts are not needed: 40 facts across a few draws, each a new_fact event
_CONCEPTS = [("c.hba1c", 5.4, "%", "4.0-5.6 %"), ("c.glucose", 92, "mg/dL", "70-99 mg/dL"),
             ("c.ldl_c", 110, "mg/dL", "0-129 mg/dL"), ("c.hdl_c", 55, "mg/dL", "40-100 mg/dL"),
             ("c.triglycerides", 120, "mg/dL", "0-149 mg/dL"), ("c.alt", 25, "U/L", "7-56 U/L"),
             ("c.creatinine", 0.9, "mg/dL", "0.6-1.3 mg/dL"), ("c.hemoglobin", 14.2, "g/dL", "12-17.5 g/dL"),
             ("c.platelets", 250, "10*3/uL", "150-400 10*3/uL"), ("c.wbc", 6.1, "10*3/uL", "4-11 10*3/uL")]


def _forty_facts_over_ten_seconds(ctx, trig_poll, t0: datetime, person: str = PID) -> list[str]:
    """Four draws of 10 labs, written at t0, t0+3s, t0+6s and t0+10s, with a trigger poll after each write."""
    ids = []
    for i, sec in enumerate((0, 3, 6, 10)):
        day = (T0 - timedelta(days=30 * (4 - i))).date().isoformat()
        ids += add_facts(ctx, person, [draw(f"d{i}", day, [{"concept": c, "value": v + i * 0.01, "unit": u,
                                                             "reference_range": rr} for c, v, u, rr in _CONCEPTS])])
        assert trig_poll(t0 + timedelta(seconds=sec)) == [], "no run while events keep arriving"
    assert len(ids) == 40
    return ids


def _trigger(ctx, tmp_path, cfg=None) -> Trigger:
    cfg = cfg or fixture_cfg()
    return Trigger(Part2API(ctx), cfg.trigger, RunStore(tmp_path / "trig.sqlite"))


def _drain(trig: Trigger, at: datetime) -> list:
    """Poll now and once more after the quiet window; return all run requests."""
    win = timedelta(seconds=int(trig.cfg.get("batch_seconds", 120)) + 1)
    return trig.poll(at) + trig.poll(at + win)


# ----------------------------------------------------------------------------- T1


def test_t1_forty_events_in_ten_seconds_one_run(mem_ctx, tmp_path):
    ctx = mem_ctx
    cfg = fixture_cfg()
    pipe = Pipeline(ctx, cfg, FakeLLM())
    last = ctx.outbox.last_id()
    t = T0
    ids = _forty_facts_over_ten_seconds(ctx, pipe.trigger.poll, t)
    evs = [e for e in ctx.outbox.poll(last) if e.type == "new_fact" and e.patient_id == PID]
    assert len(evs) == 40
    # still inside the quiet window measured from the last event
    assert pipe.trigger.poll(t + timedelta(seconds=10 + cfg.trigger["batch_seconds"] - 1)) == []

    outs = pipe.poll(t + timedelta(seconds=10 + cfg.trigger["batch_seconds"]))
    assert len(outs) == 1
    assert outs[0].record.person_id == PID
    assert sorted(outs[0].record.trigger["events"]) == sorted(e.event_id for e in evs)
    assert len(pipe.store.runs(PID)) == 1
    # nothing left pending: later polls produce no second run
    assert pipe.poll(t + timedelta(hours=1)) == []
    assert len(pipe.store.runs(PID)) == 1
    assert len(ids) == 40


def test_t1_events_split_across_polls_still_batch_to_one(mem_ctx, tmp_path):
    """Events written between polls inside the window join the same batch."""
    ctx = mem_ctx
    trig = _trigger(ctx, tmp_path)
    add_facts(ctx, PID, [draw("a", "2026-10-01", [{"concept": c, "value": v, "unit": u} for c, v, u, _ in _CONCEPTS[:5]])])
    assert trig.poll(T0) == []
    add_facts(ctx, PID, [draw("b", "2026-10-02", [{"concept": c, "value": v, "unit": u} for c, v, u, _ in _CONCEPTS[5:]])])
    assert trig.poll(T0 + timedelta(seconds=10)) == []
    reqs = trig.poll(T0 + timedelta(seconds=10 + trig.cfg["batch_seconds"]))
    assert len(reqs) == 1 and len(reqs[0].trigger["events"]) == 10


# ----------------------------------------------------------------------------- T2


def test_t2_write_inferred_plan_event_but_no_run(mem_ctx, tmp_path):
    ctx = mem_ctx
    api = Part2API(ctx)
    ids = add_facts(ctx, PID, [draw("a", "2026-10-01", [{"concept": "c.hba1c", "value": 5.4, "unit": "%"}])])
    trig = _trigger(ctx, tmp_path)
    assert len(_drain(trig, T0)) == 1                       # the lab itself runs once

    last = ctx.outbox.last_id()
    pid_fact = api.write_inferred(PID, "plan", {"text": "repeat HbA1c in 3 months"}, ids, "r-test")
    evs = ctx.outbox.poll(last)
    assert any(e.fact_id == pid_fact and e.type == "new_fact" for e in evs), "write_inferred must emit an event"
    assert all(e.payload.get("kind") == "plan" for e in evs if e.type == "new_fact")

    assert _drain(trig, T0 + timedelta(hours=1)) == []
    assert any("plan" in i["why"] for i in trig.ignored)


@pytest.mark.parametrize("kind", ["hypothesis", "question"])
def test_t2_other_inferred_kinds_never_trigger(mem_ctx, tmp_path, kind):
    ctx = mem_ctx
    api = Part2API(ctx)
    ids = add_facts(ctx, PID, [draw("a", "2026-10-01", [{"concept": "c.hba1c", "value": 5.4, "unit": "%"}])])
    trig = _trigger(ctx, tmp_path)
    _drain(trig, T0)
    api.write_inferred(PID, kind, {"text": "x"}, ids, "r-test")
    assert _drain(trig, T0 + timedelta(hours=1)) == []


# ----------------------------------------------------------------------------- T3

REVIEW_AT = datetime(2026, 11, 20, 15, 0, tzinfo=timezone.utc)


def _seed_lab(ctx):
    doc, _ = ctx.rawstore.put("HbA1c 7.4 % [ref 4.0-5.6]", patient_id=PID, doc_type="lab_report", authored_at=T0,
                              authored_precision="day", source="synthetic", synthetic=True, licence="synthetic",
                              received_at=T0)
    f = build_fact(patient_id=PID, concept_id="c.hba1c", kind="measurement", assertion="present", value=57.4,
                   unit="mmol/mol", original_value="7.4", original_unit="%", reference_range="4.0-5.6 %",
                   valid_from=T0, valid_precision="day", recorded_at=T0, doc_id=doc.doc_id, extractor="fixture",
                   run_id="r0", label_role="input", schema_version=ctx.registry.version)
    commit(ctx, doc, [f], at=T0)
    return f


def _review_plan() -> dict:
    return {"run_id": "r-test", "pass_no": 1, "entries": [
        {"entry_id": "e1", "label": "panel", "rule_items": [], "conflicts": [], "flags": [],
         "panel_items": [{"key": "lifestyle:sleep", "action_type": "lifestyle", "target": "sleep", "priority": "routine",
                          "retest_days": None, "why": "x", "cites": ["f1"], "person_text": "Sleep well."}]}],
        "hypotheses": [{"hid": "h1", "key": "hyp:x", "name": "hypermobility spectrum disorder",
                        "codes": {"hpo": [], "icd10": None}, "bucket": "consider", "for": ["f1"]}]}


def _review(**kw) -> ReviewDecision:
    base = dict(run_id="r-test", reviewer_id="dr-test", decided_at=REVIEW_AT, items=[], hypotheses=[])
    base.update(kw)
    return ReviewDecision(**base)


def _setup_review(ctx, tmp_path):
    f = _seed_lab(ctx)
    cfg = fixture_cfg()
    pipe = Pipeline(ctx, cfg, FakeLLM())
    win = timedelta(seconds=cfg.trigger["batch_seconds"] + 1)
    assert len(pipe.trigger.poll(T0) + pipe.trigger.poll(T0 + win)) == 1     # the lab's own run request
    return f, pipe, win


def test_t3_reject_only_review_no_run(mem_ctx, tmp_path):
    ctx = mem_ctx
    f, pipe, win = _setup_review(ctx, tmp_path)
    last = ctx.outbox.last_id()
    d = _review(items=[ItemDecision(entry_id="e1", decision="reject", reason="not relevant now")])
    writeback.submit_review(Part2API(ctx), ctx, d, _review_plan(), {"person_id": PID, "fact_alias": {"f1": f.fact_id}})
    evs = ctx.outbox.poll(last)
    assert evs and all(e.payload.get("doc_type") == "clinician_review" for e in evs if e.type == "new_fact")
    t = REVIEW_AT + timedelta(days=1)
    assert pipe.poll(t) + pipe.poll(t + win) == []
    assert pipe.store.runs(PID) == []
    assert any(i["why"] == "decision-only clinician review" for i in pipe.trigger.ignored)


def test_t3_rule_out_only_review_no_run(mem_ctx, tmp_path):
    """A hypothesis rule-out writes a c.condition (absent) state fact; that is still a pure decision."""
    ctx = mem_ctx
    f, pipe, win = _setup_review(ctx, tmp_path)
    last = ctx.outbox.last_id()
    d = _review(hypotheses=[HypothesisDecision(hid="h1", decision="rule_out", reason="exam normal",
                                               reopen_after_days=180)])
    writeback.submit_review(Part2API(ctx), ctx, d, _review_plan(), {"person_id": PID, "fact_alias": {"f1": f.fact_id}})
    evs = [e for e in ctx.outbox.poll(last) if e.type == "new_fact"]
    assert any(e.payload.get("concept_id") == "c.condition" for e in evs)
    t = REVIEW_AT + timedelta(days=1)
    assert pipe.poll(t) + pipe.poll(t + win) == []
    assert pipe.store.runs(PID) == []


def test_t3_confirm_only_review_no_run(mem_ctx, tmp_path):
    """A hypothesis confirm writes a c.condition (present) state fact; still a decision (ADR P2-010)."""
    ctx = mem_ctx
    f, pipe, win = _setup_review(ctx, tmp_path)
    last = ctx.outbox.last_id()
    d = _review(hypotheses=[HypothesisDecision(hid="h1", decision="confirm", reason="exam confirms")])
    writeback.submit_review(Part2API(ctx), ctx, d, _review_plan(), {"person_id": PID, "fact_alias": {"f1": f.fact_id}})
    evs = [e for e in ctx.outbox.poll(last) if e.type == "new_fact"]
    assert any(e.payload.get("concept_id") == "c.condition" for e in evs)
    t = REVIEW_AT + timedelta(days=1)
    assert pipe.poll(t) + pipe.poll(t + win) == []
    assert pipe.store.runs(PID) == []


def test_t3_corrected_lab_value_one_run(mem_ctx, tmp_path):
    ctx = mem_ctx
    f, pipe, win = _setup_review(ctx, tmp_path)
    last = ctx.outbox.last_id()
    d = _review(items=[ItemDecision(entry_id="e1", decision="reject", reason="not now")],
                fact_corrections=[{"fact_id": "f1", "kind": "wrong_value", "correct_value": 6.4, "unit": "%"}])
    writeback.submit_review(Part2API(ctx), ctx, d, _review_plan(), {"person_id": PID, "fact_alias": {"f1": f.fact_id}})
    evs = ctx.outbox.poll(last)
    assert any(e.type == "superseded_fact" and e.fact_id == f.fact_id for e in evs)
    assert any(e.type == "new_fact" and e.payload.get("kind") == "measurement" for e in evs)
    t = REVIEW_AT + timedelta(days=1)
    outs = pipe.poll(t) + pipe.poll(t + win)
    assert len(outs) == 1 and outs[0].record.person_id == PID
    assert len(pipe.store.runs(PID)) == 1


# ----------------------------------------------------------------------------- T4


def test_t4_same_state_same_snapshot_id(mem_ctx, tmp_path):
    cfg = fixture_cfg()
    s, a = scenario_snapshot(mem_ctx, cfg, "SYN-003")
    b = snapshot(mem_ctx, cfg, s["person_id"], s["run_at"])
    assert a.snapshot_id == b.snapshot_id
    # a fresh configuration load of the same files gives the same id too
    c = snapshot(mem_ctx, fixture_cfg(), s["person_id"], s["run_at"])
    assert c.snapshot_id == a.snapshot_id


def test_t4_same_state_in_another_workspace_same_id(tmp_path):
    """The same evidence loaded into a fresh workspace (new ingestion run ids) gives the same snapshot_id."""
    from accum.context import Context

    ids = []
    for name in ("w1", "w2"):
        ctx = Context.create(workspace=tmp_path / name, namespace="mem", factstore="memory")
        try:
            _, snap = scenario_snapshot(ctx, fixture_cfg(), "SYN-003")
            ids.append(snap.snapshot_id)
        finally:
            ctx.close()
    assert ids[0] == ids[1]


def test_t4_changing_one_card_file_changes_snapshot_id(mem_ctx, tmp_path):
    cfg = fixture_cfg()
    s, a = scenario_snapshot(mem_ctx, cfg, "SYN-003")
    assert a.cards, "SYN-003 should select at least one context card"
    card_id = a.cards[0].split("@")[0]
    cdir = copy_config(tmp_path)
    path = next(p for p in (cdir / "cards").rglob("*.yaml") if yaml.safe_load(p.read_text()).get("card_id") == card_id)
    card = yaml.safe_load(path.read_text())
    card["text"] = card["text"].rstrip() + " (edited for test T4)"
    path.write_text(yaml.safe_dump(card, sort_keys=False))
    cfg2 = fixture_cfg(config_dir=cdir)
    b = snapshot(mem_ctx, cfg2, s["person_id"], s["run_at"])
    assert b.cards == a.cards
    assert b.snapshot_id != a.snapshot_id
    # an unchanged copy of the configuration keeps the id
    same = snapshot(mem_ctx, fixture_cfg(config_dir=copy_config(tmp_path / "copy2")), s["person_id"], s["run_at"])
    assert same.snapshot_id == a.snapshot_id


def test_t4_new_fact_changes_snapshot_id(mem_ctx):
    cfg = fixture_cfg()
    s, a = scenario_snapshot(mem_ctx, cfg, "SYN-003")
    add_facts(mem_ctx, s["person_id"], [draw("x", "2024-08-01", [{"concept": "c.alt", "value": 30, "unit": "U/L"}])])
    later = s["run_at"] + timedelta(days=1)
    b = snapshot(mem_ctx, cfg, s["person_id"], later)
    assert b.snapshot_id != a.snapshot_id


# ----------------------------------------------------------------------------- T5 and T6


def _syn003_run(ctx, budget=None, llm=None):
    s = load_scenario(ctx, "SYN-003")
    llm = llm or FakeLLM()
    pipe = Pipeline(ctx, fixture_cfg(), llm)
    out = pipe.run(s["person_id"], valid_at=s["run_at"], known_at=s["run_at"], budget=budget)
    return pipe, llm, out


def test_t5_budget_three_calls_degrades_not_fails(mem_ctx):
    cfg = fixture_cfg()
    budget = {**cfg.budget, "max_calls": 3}
    pipe, llm, out = _syn003_run(mem_ctx, budget=budget)
    rec = pipe.store.run(out.run_id)
    assert out.record.depth == "full"
    assert rec["status"] == "degraded"
    assert rec["final_plan_id"] and pipe.store.plan(rec["final_plan_id"]) is not None     # the run completed
    assert len(llm.calls) <= 3 and rec["budget"]["used"]["calls"] <= 3
    skipped = rec["budget"]["skipped"]
    assert skipped, "the skipped steps must be listed"
    assert rec["degraded_reasons"] == [f"{s['step']}: {s['reason']}" for s in skipped]
    steps = {s["step"] for s in skipped}
    # five seats at full depth but only three calls: two seats abstained, and optional steps were skipped
    abstained = [d for d, st in out.track["panel_plan"]["seats"].items() if st == "abstained"]
    assert len(abstained) == 2 and {f"doctor:{d}" for d in abstained} <= steps
    assert steps & {"critic", "patch", "panel_adjudicator", "person_text"}


def test_t5_full_budget_not_degraded(mem_ctx):
    pipe, llm, out = _syn003_run(mem_ctx)
    rec = pipe.store.run(out.run_id)
    assert rec["status"] != "degraded" and rec["budget"]["skipped"] == []
    assert rec["degraded_reasons"] == []


def test_t6_run_record_has_every_prompt_response_and_tokens(mem_ctx):
    pipe, llm, out = _syn003_run(mem_ctx)
    logged = pipe.store.calls(out.run_id)
    assert len(logged) == len(llm.calls) >= 6           # five doctors plus post-doctor steps
    for sent, rec in zip(llm.calls, logged):
        assert rec["role"] == sent["role"] and rec["doctor_id"] == sent["doctor_id"]
        assert rec["system"] == sent["system"] and rec["blocks"] == sent["blocks"]
        assert rec["response"] == sent["response"]
        text = sent["system"] + "\n\n" + "\n\n".join(sent["blocks"])
        assert rec["tokens_in"] == estimate_tokens(text) > 0
        assert rec["tokens_out"] == estimate_tokens(sent["response"]) > 0
        assert rec["prompt_hash"] and rec["prompt_version"]
    # the persisted run record lists each call with its tokens, and the budget totals add up
    run = pipe.store.run(out.run_id)
    assert [c["call_id"] for c in run["calls"]] == [c["call_id"] for c in logged]
    assert all(c["tokens_in"] > 0 and c["tokens_out"] > 0 for c in run["calls"])
    assert run["budget"]["used"]["input_tokens"] == sum(c["tokens_in"] for c in logged)
    assert run["budget"]["used"]["output_tokens"] == sum(c["tokens_out"] for c in logged)
    assert run["budget"]["used"]["calls"] == len(logged)


def test_t6_run_store_is_append_only(mem_ctx):
    import sqlite3

    pipe, llm, out = _syn003_run(mem_ctx)
    with pytest.raises(sqlite3.DatabaseError):
        pipe.store.db.execute("UPDATE calls SET response='x' WHERE run_id=?", (out.run_id,))
    with pytest.raises(sqlite3.DatabaseError):
        pipe.store.db.execute("DELETE FROM calls WHERE run_id=?", (out.run_id,))
