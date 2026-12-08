"""P2-13 review UI and delivery (designdoc2 P2-13 U1-U4).

The pages are driven through Streamlit's AppTest with an in-memory Part 1 fact store: the Context, the Part 2 work
directory and the Config are put into session state (the pages' documented test hook), and the run comes from
act.review.decisions.seed_demo (SYN-001 on the scripted fake model)."""
from __future__ import annotations

import copy
import dataclasses
from datetime import datetime, timezone
from pathlib import Path

import pytest

from act.config_loader import load_config
from act.review import decisions as D
from act.review.delivery import can_release, requires_review, review_reasons

pytestmark = pytest.mark.unit

PAGES = Path(__file__).resolve().parents[2] / "app" / "pages"
REVIEW = str(PAGES / "review.py")
TRAIL = str(PAGES / "run_trail.py")
REGISTRIES = str(PAGES / "registries.py")


@pytest.fixture(scope="module")
def prod_cfg():
    return load_config()


@pytest.fixture()
def seeded(mem_ctx, tmp_path, prod_cfg):
    wd = tmp_path / "p2"
    rid = D.seed_demo(mem_ctx, wd, cfg=prod_cfg)
    ws = D.open_workspace(mem_ctx, cfg=prod_cfg, workdir=wd)
    return ws, rid


def _app(path: str, ws):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(path, default_timeout=60)
    at.session_state["act_ctx"] = ws.ctx
    at.session_state["act_workdir"] = str(ws.workdir)
    at.session_state["act_cfg"] = ws.cfg
    return at


def _text(at) -> str:
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption] + [e.value for e in at.error]
    parts += [w.value for w in at.warning] + [s.value for s in at.subheader] + [t.value for t in at.title]
    return "\n".join(str(p) for p in parts)


def _entry(rv, label=None, panel_only=False):
    for e in rv.plan.entries:
        if label and e.label != label:
            continue
        if panel_only and e.rule_items:
            continue
        return e
    raise AssertionError(f"no entry with label {label}")


# ----------------------------------------------------------------------------------------------- U1


def test_u1_review_page_renders_syn001_and_blocks_reject_without_reason(seeded):
    ws, rid = seeded
    rv = D.load_run(ws.store, rid)
    labels = {e.label for e in rv.plan.entries}
    assert {"guideline", "panel"} <= labels                       # the seed gives the page something to show
    at = _app(REVIEW, ws)
    at.run()
    assert not at.exception, at.exception
    text = _text(at)
    for e in rv.plan.entries:
        for fr in e.rule_items:
            assert fr.rule["action_text_doctor"] in text            # rule text verbatim
            assert fr.rule["rule_id"] in text
    assert "of 3 doctors" in text                                   # panel support
    assert any("suboptimal glycaemic control" in m for m in [m.value for m in at.markdown])  # hypothesis
    assert any(ex.label.startswith("Source ") for ex in at.expander)    # citations open the source fact

    target = rv.plan.entries[0].entry_id
    at.radio(key=f"dec_{target}").set_value("reject").run()
    assert not at.exception
    assert any("reason is required" in e.value for e in at.error)   # inline error, before submitting
    at.button(key="submit_review").click().run()
    assert not at.exception
    assert ws.store.reviews(rid) == []                              # blocked
    assert "reason is required" in " ".join(e.value for e in at.error)
    assert at.session_state["review_errors"]

    at.text_input(key=f"reason_{target}").input("done last month at another clinic").run()
    assert not any("reason is required" in e.value for e in at.error)


def test_u1_run_trail_and_registries_pages_render(seeded):
    ws, rid = seeded
    at = _app(TRAIL, ws)
    at.run()
    assert not at.exception, at.exception
    succ = " ".join(s.value for s in at.success)
    assert "Doctor isolation" in succ and "0 breaches" in succ      # canary scan shown green
    text = _text(at)
    assert "Pass 0 side by side" in text and "Snapshot lineage" in text and "Routes:" in text
    at.selectbox(key="trail_call").set_value(at.selectbox(key="trail_call").options[-1]).run()
    assert not at.exception

    at2 = _app(REGISTRIES, ws)
    at2.run()
    assert not at2.exception, at2.exception


# ----------------------------------------------------------------------------------------------- U2


def test_u2_submit_writes_one_review_and_one_clinician_review_document(seeded):
    ws, rid = seeded
    rv = D.load_run(ws.store, rid)
    person = rv.person_id
    before = len(ws.ctx.rawstore.list(person, doc_type="clinician_review"))
    at = _app(REVIEW, ws)
    at.run()
    rejected = rv.plan.entries[0].entry_id
    for e in rv.plan.entries:
        at.radio(key=f"dec_{e.entry_id}").set_value("reject" if e.entry_id == rejected else "accept")
    at.run()
    at.text_input(key=f"reason_{rejected}").input("not appropriate now").run()
    hid = D.hypothesis_ids(rv.plan_dict)[0]
    at.radio(key=f"hyp_{hid}").set_value("rule_out").run()
    at.number_input(key=f"hyp_reopen_{hid}").set_value(180).run()
    at.text_input(key="rf_reason").input("kidney labs done elsewhere").run()
    at.button(key="rf_add").click().run()
    at.toggle(key="release_to_person").set_value(True).run()
    at.button(key="submit_review").click().run()
    assert not at.exception, at.exception
    assert not at.session_state["review_errors"], at.session_state["review_errors"]

    reviews = ws.store.reviews(rid)
    assert len(reviews) == 1
    body = reviews[0]["body"]
    assert {d["entry_id"]: d["decision"] for d in body["items"]}[rejected] == "reject"
    assert body["hypotheses"][0] == {**body["hypotheses"][0], "hid": hid, "decision": "rule_out",
                                     "reopen_after_days": 180}
    assert body["release_to_person"] is True and len(body["rule_flags"]) == 1
    docs = ws.ctx.rawstore.list(person, doc_type="clinician_review")
    assert len(docs) == before + 1
    result = at.session_state["review_result"]
    assert result["clinician_review_doc"] == docs[-1].doc_id and result["facts_written"] > 0
    assert Path(result["applicability_flags"]).exists()             # FB8 routed
    assert ws.store.run(rid)["status"] == "delivered"
    assert D.delivery_status(ws, D.load_run(ws.store, rid))["releasable"]


def test_u2_decision_routing_to_feedback_channels(seeded):
    ws, rid = seeded
    rv = D.load_run(ws.store, rid)
    state = D.empty_state()
    panel = _entry(rv, "panel")
    state["items"] = {e.entry_id: {"decision": "accept"} for e in rv.plan.entries}
    state["items"][panel.entry_id] = {"decision": "edit", "edits": {"priority": "moderate", "text": "Recheck soon."}}
    state["card_feedback"] = [{"card_id": "screen-uspstf-breast", "relevant": False, "note": "done"},
                              {"proposed_card": {"card_id": "env-test-card", "domain": "environment",
                                                 "text": "A test card.", "source": "clinician"}}]
    state["added_actions"] = [{"action_type": "order_test", "target": "vitamin B12"}]
    state["field_requests"] = [{"field": "tick_exposure_history", "description": "Documented tick bite.",
                                "kind": "event", "why": "Lyme work-up"}]
    dec, errs = D.build_decision(rid, "dr-test", rv.plan_dict, state)
    assert not errs
    assert dec.items and next(i for i in dec.items if i.entry_id == panel.entry_id).edits == {
        "priority": "moderate", "text": "Recheck soon."}
    res = D.submit(ws, rv, dec)
    assert not res.errors
    assert ws.card_feedback.stats()["screen-uspstf-breast"]["irrelevant"] == 1                     # FB10
    assert Path(res.proposed_cards[0]).is_relative_to(ws.workdir)                                  # FB10 proposed
    assert any(p["value"] == "vitamin_b12" for p in ws.vocab.open())                               # FB7
    assert ws.needs.votes("tick_exposure_history") == 1                                            # FB6
    assert res.field_requests[0]["field"] == "tick_exposure_history" and res.field_requests[0]["concept_id"]
    assert ws.needs.activated("tick_exposure_history")              # clinician request: no vote threshold
    assert panel.panel_items[0]["key"] in res.candidates_recorded                                  # FB9
    assert len(ws.store.reviews(rid)) == 1
    assert ws.store.run(rid)["status"] == "awaiting_review"         # reviewed but not released


def test_u2_validation_errors_are_keyed_inline(seeded):
    ws, rid = seeded
    rv = D.load_run(ws.store, rid)
    eid = rv.plan.entries[0].entry_id
    state = D.empty_state()
    state["items"] = {eid: {"decision": "reject", "reason": "  "}}
    state["rule_flags"] = [{"rule_id": "DM_KIDNEY_ANNUAL", "reason": ""}]
    state["fact_corrections"] = [{"fact_id": "f1", "kind": "wrong_value"}]
    dec, errs = D.build_decision(rid, "dr", rv.plan_dict, state)
    assert dec is None
    assert set(errs) == {f"item:{eid}", "rule_flags:0", "fact_corrections:0"}
    assert ws.store.reviews(rid) == []


# ----------------------------------------------------------------------------------------------- U3


def test_u3_person_view_never_shows_doctor_text_rule_ids_support_or_hypotheses(seeded):
    ws, rid = seeded
    rv = D.load_run(ws.store, rid)
    bad = D.forbidden_person_strings(rv.plan)
    assert any("DM_" in b for b in bad) and any("doctors" in b for b in bad)
    view = D.person_preview(rv.plan, ws.cfg)
    flat = "\n".join(t for v in view.values() for t in v)
    assert flat                                                      # something to show
    for e in rv.plan.entries:                                        # rule items in their patient text, verbatim
        for fr in e.rule_items:
            assert fr.rule["action_text_patient"] in flat
    for b in bad:
        assert b not in flat, b
    assert "hypothes" not in flat.lower() and "support" not in flat.lower()

    at = _app(REVIEW, ws)
    at.run()
    at.radio(key="view_mode").set_value("Person view preview").run()
    assert not at.exception, at.exception
    body = "\n".join(m.value for m in at.markdown)
    for title in ("Going well", "Watching", "Work on", "Needs a doctor", "Retest"):
        assert f"**{title}**" in body
    for b in bad:
        assert b not in body, b
    assert "of 3 doctors" not in body and "suboptimal glycaemic control" not in body


def test_u3_person_preview_follows_decisions(seeded):
    ws, rid = seeded
    rv = D.load_run(ws.store, rid)
    panel = _entry(rv, "panel")
    old = panel.panel_items[0]["person_text"]
    state = {"items": {panel.entry_id: {"decision": "edit", "edits": {"text": "Book a repeat blood test."}}}}
    flat = "\n".join(t for v in D.person_preview(rv.plan, ws.cfg, state).values() for t in v)
    assert "Book a repeat blood test." in flat and old not in flat
    state = {"items": {panel.entry_id: {"decision": "reject", "reason": "x"}}}
    flat = "\n".join(t for v in D.person_preview(rv.plan, ws.cfg, state).values() for t in v)
    assert old not in flat

    # in the page: decisions survive switching to the preview and back
    at = _app(REVIEW, ws)
    at.run()
    at.radio(key=f"dec_{panel.entry_id}").set_value("reject").run()
    at.text_input(key=f"reason_{panel.entry_id}").input("not now").run()
    at.radio(key="view_mode").set_value("Person view preview").run()
    assert not at.exception, at.exception
    assert old not in "\n".join(m.value for m in at.markdown)
    at.radio(key="view_mode").set_value("Clinician review").run()
    assert at.radio(key=f"dec_{panel.entry_id}").value == "reject"
    assert at.text_input(key=f"reason_{panel.entry_id}").value == "not now"


# ----------------------------------------------------------------------------------------------- U4


def test_u4_quick_pass_wellness_releasable_without_review_clinical_item_requires_it(mem_ctx, tmp_path, p2cfg):
    from act.llm.fake import FakeLLM
    from act.pipeline import Pipeline
    from tests.part2.helpers import add_facts, draw

    add_facts(mem_ctx, "P-U4", [draw("d", "2026-10-01", [
        {"concept": "c.hba1c", "value": 5.2, "unit": "%"},
        {"concept": "c.sex", "kind": "demographic", "value": "female"},
        {"concept": "c.date_of_birth", "kind": "demographic", "value": "1990-01-01"}])])
    cfg = dataclasses.replace(p2cfg, delivery={**p2cfg.delivery, "wellness_only_requires_review": False})
    at = datetime(2026, 10, 5, tzinfo=timezone.utc)
    out = Pipeline(mem_ctx, cfg, FakeLLM(), workdir=tmp_path / "p2").run("P-U4", valid_at=at, known_at=at)
    plan = out.plan.model_dump(mode="json")
    assert out.record.depth == "quick" and plan["wellness"]["going_well"]
    assert not any(e["rule_items"] for e in plan["entries"]) and not plan["hypotheses"]
    assert review_reasons(plan, cfg.delivery, cfg=cfg) == []
    assert can_release(plan, cfg.delivery, cfg=cfg)
    assert out.record.status == "delivered" and out.record.review["required"] is False

    # the default (safe) policy still holds it for review
    assert review_reasons(plan, p2cfg.delivery) == ["wellness_only_requires_review"]
    assert not can_release(plan, p2cfg.delivery)

    # any clinical item makes review required, whatever the wellness policy
    test_item = {"key": "test:hba1c", "action_type": "repeat_test", "family": "test", "target": "hba1c",
                 "priority": "high", "retest_days": 90, "cites": [], "support": 1, "of": 1}
    clinical = {
        "panel test": dict(copy.deepcopy(plan), entries=plan["entries"] + [
            {"entry_id": "e-x", "label": "panel", "rule_items": [], "panel_items": [test_item], "conflicts": [],
             "flags": [], "display_priority": "high"}]),
        "panel item, family from cfg": dict(copy.deepcopy(plan), entries=[
            {"entry_id": "e-y", "label": "panel", "rule_items": [], "conflicts": [], "flags": [],
             "display_priority": "routine",
             "panel_items": [{k: v for k, v in test_item.items() if k != "family"} | {"action_type": "referral"}]}]),
        "rule item": dict(copy.deepcopy(plan), entries=[
            {"entry_id": "e-z", "label": "guideline", "rule_items": [{"rule": {"rule_id": "R"}}], "panel_items": [],
             "conflicts": [], "flags": [], "display_priority": "routine"}]),
        "hypothesis": dict(copy.deepcopy(plan), hypotheses=[{"hid": "h1", "name": "x"}]),
        "urgent": dict(copy.deepcopy(plan), urgent_alerts=["GLY_URGENT_TEST"]),
        "tracks disagree": dict(copy.deepcopy(plan), entries=[dict(plan["entries"][0], label="tracks_disagree")]),
    }
    for name, p in clinical.items():
        assert requires_review(p, cfg.delivery, cfg=cfg), name
        assert not can_release(p, cfg.delivery, cfg=cfg), name
        assert can_release(p, cfg.delivery, [{"body": {"release_to_person": True}}], cfg=cfg), name
