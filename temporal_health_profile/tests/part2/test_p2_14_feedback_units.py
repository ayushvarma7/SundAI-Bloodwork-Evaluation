"""Unit tests for the P2-14 feedback modules: vocabulary registry (FB7/E4), rule candidates (FB8/FB9/E5),
card feedback (FB10) and panel statistics (FB11)."""
from __future__ import annotations

import csv
from datetime import datetime, timezone

import pytest

from act.config_loader import load_config
from act.feedback.card_feedback import CardFeedback, propose_card
from act.feedback.rule_candidates import (CandidateTracker, check_expr, draft_candidates,
                                          export_applicability_flags)
from act.feedback.stats import compute, panel_stats
from act.feedback.vocab_registry import VocabRegistry
from act.llm.fake import FakeLLM

pytestmark = pytest.mark.unit
FIX = "tests/fixtures/part2"


@pytest.fixture(scope="module")
def cfg():
    return load_config(rules_dir=f"{FIX}/rules", variables_path=f"{FIX}/variables.yaml")


# ----------------------------------------------------------------------------- FB7 / E4 (registry half)


def test_e4_unknown_target_proposed_then_active_after_approval(tmp_path):
    reg = VocabRegistry(tmp_path / "vocab.sqlite")
    c1 = load_config(vocab_registry=reg)
    assert "vitamin_b12" not in c1.alias_index
    ids = reg.propose_unknown_targets([{"action_type": "order_test", "target": "vitamin B12"}], c1, "clinician:dr1")
    assert len(ids) == 1
    assert [p["value"] for p in reg.open() if p["kind"] == "target_alias"] == ["vitamin_b12"]
    assert load_config(vocab_registry=reg).alias_index.get("vitamin_b12") is None   # not before approval
    reg.approve(ids[0], "reviewer")
    assert [p["value"] for p in reg.active()] == ["vitamin_b12"]   # only the approved proposal is active
    c2 = load_config(vocab_registry=reg)
    assert c2.normalize_target("vitamin_b12") == "vitamin_b12" and "vitamin_b12" in c2.alias_index


def test_vocab_action_type_activation_reaches_enums(tmp_path):
    reg = VocabRegistry(tmp_path / "vocab.sqlite")
    pid = reg.propose("action_type", "home_test_kit", family="test", source="clinician:dr1", reason="new")
    reg.approve(pid, "reviewer")
    c = load_config(vocab_registry=reg)
    assert "home_test_kit" in c.ACTION_TYPES and c.family("home_test_kit") == "test"
    assert "home_test_kit" in c.draft_schema["properties"]["actions"]["items"]["properties"]["action_type"]["enum"]


def test_vocab_registry_is_versioned_and_idempotent(tmp_path):
    reg = VocabRegistry(tmp_path / "vocab.sqlite")
    q = [{"kind": "action_type", "value": "teleconsult", "source": "rule:X", "reason": "unmapped"}]
    a, b = reg.sync_queue(q), reg.sync_queue(q)
    assert a == b and len(reg.open()) == 1
    reg.reject(a[0], "reviewer", "use diagnostic_visit")
    assert reg.all()[0]["status"] == "rejected" and reg.all()[0]["version"] == 2
    with pytest.raises(ValueError):
        reg.approve(a[0], "reviewer")
    import sqlite3
    with pytest.raises(sqlite3.DatabaseError):
        with reg.db:
            reg.db.execute("UPDATE vocab_versions SET status='active'")


# ----------------------------------------------------------------------------- FB9 / E5


def _tracker(tmp_path, runs_vit_d=3, runs_ferritin=3):
    t = CandidateTracker(tmp_path / "cand.sqlite")
    for i in range(runs_vit_d):
        t.record_accepted(f"r{i}", f"P{i}", "test:vitamin_d", "order_test", "vitamin_d", ["c.vitamin_d_25oh"],
                          "Ask your doctor about a vitamin D test.", "routine", 365)
    for i in range(runs_ferritin):
        t.record_accepted(f"q{i}", f"P{i}", "test:ferritin", "order_test", "ferritin", ["c.ferritin"],
                          "A ferritin test may help.", "routine", 180)
    t.record_accepted("z1", "P9", "test:ck", "order_test", "ck", [], "", "routine", None)   # only one run
    return t


SCRIPT = {"rules": [
    {"match": {"role": "rule_candidate", "prompt_contains": "target vitamin_d"},
     "respond": {"trigger_expr": "missing(hba1c) and age >= 50", "why": "older adults without recent labs"}},
    {"match": {"role": "rule_candidate", "prompt_contains": "target ferritin"},
     "respond": {"trigger_expr": "sqrt(hba1c) > 2", "why": "uses a function"}},
]}


def test_e5_candidate_passes_safe_expr_and_bad_draft_is_rejected(tmp_path, cfg):
    t = _tracker(tmp_path)
    assert {c["key"] for c in t.candidates(3)} == {"test:vitamin_d", "test:ferritin"}
    exported, rejected = draft_candidates(t, cfg, FakeLLM(SCRIPT), 3, "2026-11-29", store_dir=tmp_path / "exp")
    assert [r["rule_id"] for r in exported] == ["CAND_VITAMIN_D_1"]
    assert check_expr(cfg, exported[0]["trigger_expr"])[0]
    cfg.binding.check(exported[0]["trigger_expr"])     # the rules team's own checker accepts it
    assert [r["key"] for r in rejected] == ["test:ferritin"] and "checker" in rejected[0]["reason"]
    with open(tmp_path / "exp" / "2026-11-29" / "candidate_rules.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["rule_id"] for r in rows] == ["CAND_VITAMIN_D_1"]
    r = rows[0]
    assert list(r) == ["rule_id", "pathway", "trigger_expr", "action_text_doctor", "action_text_patient", "priority",
                       "retest_days", "source", "section", "evidence_grade", "team_judgment"]   # their 11 columns
    assert r["team_judgment"] == "true" and r["source"] == "panel candidate; needs guideline source"
    assert r["pathway"] == "any" and r["section"]
    with open(tmp_path / "exp" / "2026-11-29" / "candidate_action_vocab.csv", newline="") as f:
        vocab = list(csv.DictReader(f))
    assert vocab == [{"rule_id": "CAND_VITAMIN_D_1", "action_types": "order_test", "tests": "vitamin_d"}]
    assert exported[0]["new_action_types"] == ["order_test"]   # not used by any rule in the rules' vocab
    # the exported rows load through the rules team's own loader (real format, appended to a copy of the table)
    import shutil
    d = tmp_path / "rules_copy"
    shutil.copytree(f"{FIX}/rules", d)
    with open(d / "rule_table.csv", "a", newline="") as f:
        csv.DictWriter(f, fieldnames=list(rows[0])).writerow(rows[0])
    with open(d / "action_vocab.csv", "a", newline="") as f:
        csv.DictWriter(f, fieldnames=list(vocab[0])).writerow(vocab[0])
    loaded = {x.rule_id: x for x in cfg.binding.load(d)}
    assert loaded["CAND_VITAMIN_D_1"].action_types == ("order_test",)
    assert loaded["CAND_VITAMIN_D_1"].tests == ("vitamin_d",)


def test_e5_unmapped_variable_rejected(tmp_path, cfg):
    t = _tracker(tmp_path, runs_ferritin=0)
    script = {"rules": [{"match": {"role": "rule_candidate"}, "respond": {"trigger_expr": "vit_d < 20", "why": "x"}}]}
    exported, rejected = draft_candidates(t, cfg, FakeLLM(script), 3, "d", store_dir=tmp_path)
    assert not exported and "unmapped" in rejected[0]["reason"]


def test_fb8_applicability_flags_csv(tmp_path):
    rows = [{"rule_id": "ALT_RECHECK_TEST", "run_id": "r1", "person_id": "SYN-007",
             "reason": "drawn the day after prolonged exercise", "cites": ["f230", "card:population-exercise-labs"]}]
    p = export_applicability_flags(tmp_path, rows, "2026-11-29")
    export_applicability_flags(tmp_path, [{**rows[0], "run_id": "r2", "source": "clinician"}], "2026-11-29")
    with open(p, newline="") as f:
        got = list(csv.DictReader(f))
    assert p.name == "applicability_flags.csv" and p.parent.name == "2026-11-29"
    assert [g["run_id"] for g in got] == ["r1", "r2"] and got[0]["source"] == "final_adjudicator"
    assert got[0]["cites"] == "f230|card:population-exercise-labs"


# ----------------------------------------------------------------------------- FB10


def test_fb10_card_feedback_and_proposals(tmp_path):
    cf = CardFeedback(tmp_path / "cards.sqlite")
    cf.record("env-lyme-northeast", "r1", True, "helpful")
    cf.record("env-lyme-northeast", "r2", False, None)
    cf.record("screen-aha-le8", "r2", True)
    s = cf.stats()
    assert s["env-lyme-northeast"] == {"relevant": 1, "irrelevant": 1, "relevance_rate": 0.5}
    p = propose_card({"card_id": "env-west-nile", "domain": "outbreak", "text": "West Nile virus season.",
                      "source": "clinician note"}, "dr1", directory=tmp_path / "proposed")
    import yaml
    body = yaml.safe_load(p.read_text())
    assert body["status"] == "proposed" and body["proposed_by"] == "dr1"
    with pytest.raises(ValueError):
        propose_card({"card_id": "x"}, "dr1", directory=tmp_path)


# ----------------------------------------------------------------------------- FB11


def test_fb11_panel_stats(tmp_path):
    from act.contracts import RunRecord
    from act.run.record import RunStore

    store = RunStore(tmp_path / "runs.sqlite")
    plan = {"entries": [
        {"entry_id": "e1", "conflicts": [], "panel_items": [{"supporters": [["coach", "a1"], ["steward", "a2"]]}]},
        {"entry_id": "e2", "conflicts": [{"type": "timing"}], "panel_items": [{"supporters": [["steward", "a3"]]}]},
    ]}
    pid = store.put_plan("r1", 2, "final", plan)
    rec = RunRecord(run_id="r1", person_id="SYN-007", trigger={}, depth="small", seats={3: "coach@1", 5: "steward@1"},
                    budget={"used": {"input_tokens": 900, "output_tokens": 100}}, final_plan_id=pid,
                    passes=[{"monitors": {"conflicts": 1, "reask_keep": 1, "reask_change": 2,
                                          "deference_without_evidence": 1, "routes": {"reask_panel": 1}}},
                            {"monitors": {}}])
    store.save_run(rec)
    store.save_run(RunRecord(run_id="r2", person_id="X", trigger={}, depth="quick"))
    store.add_review("r1", {"items": [{"entry_id": "e1", "decision": "accept"},
                                      {"entry_id": "e2", "decision": "reject", "reason": "no"}]})
    s = compute(store)
    assert s["doctor_acceptance"]["coach"] == [1, 1] and s["doctor_acceptance"]["steward"] == [1, 2]
    assert s["seat_acceptance"]["5"] == [1, 2]
    assert s["passes_max"] == 2 and s["depth_mix"] == {"small": 1, "quick": 1}
    assert s["tokens_by_depth"]["small"] == 1000 and s["conflict_rate"] == 0.5
    text = panel_stats(store, tmp_path / "panel_stats.md")
    assert "deference_without_evidence: 1" in text and "| steward | 1/2 (50%) |" in text
    assert (tmp_path / "panel_stats.md").exists()
