import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from app.guideline import grader
from app.guideline.grader import GraderError, _api_schema, compare, grade, tolerance_days, validate_extraction
from app.guideline.api import SCHEMAS, app, demo_patients

client = TestClient(app)
PLANS = Path(__file__).resolve().parents[2] / "gold_set" / "clinician_plans"
C = demo_patients()["patient_c"]


def labels(name):
    d = json.loads((PLANS / f"{name}.labels.json").read_text())
    return {"actions": d["actions"]}


def by_rule(g):
    return {i["rule_id"]: i for i in g["items"] if i["rule_id"]}


def test_tolerance():
    assert tolerance_days(90) == 22 and tolerance_days(30) == 14 and tolerance_days(365) == 91


def test_plan1_misses_kidney():
    g = grade(C, extracted=labels("patient_c_plan1_misses_kidney"))
    r = by_rule(g)
    assert r["DM_UACR"]["status"] == "missed"
    assert r["DM_A1C_ABOVE_GOAL"]["status"] == "matched"
    assert r["DM_BP"]["status"] == "matched"
    assert r["DM_UACR"]["citation"]["section"] == "§11"
    assert any(i["status"] == "extra" and i["action_type"] == "other" for i in g["items"])
    assert g["top_priority_match"] is True  # first item is A1c, a high-priority action
    assert g["summary"]["missed"] == 1


def test_plan2_12_month_a1c_interval_mismatch():
    g = grade(C, extracted=labels("patient_c_plan2_12mo_a1c"))
    r = by_rule(g)
    assert r["DM_A1C_ABOVE_GOAL"]["status"] == "interval_mismatch"
    assert r["DM_A1C_ABOVE_GOAL"]["clinician_interval_days"] == 365
    assert r["DM_UACR"]["status"] == "matched"
    assert r["DM_BP"]["status"] == "matched"
    extra = [i for i in g["items"] if i["status"] == "extra"]
    assert [e["action_type"] for e in extra] == ["lifestyle_program"]
    assert "PRE_A1C" in extra[0]["note"] or "METSYN" in extra[0]["note"]
    assert g["top_priority_match"] is True


def test_first_item_low_priority_fails_top_priority():
    ext = {"actions": [
        {"order": 1, "action_type": "bp_management", "test": None, "interval_days": 30, "source_text": "bp"},
        {"order": 2, "action_type": "routine_retest", "test": "hba1c", "interval_days": 90, "source_text": "a1c"},
    ]}
    assert grade(C, extracted=ext)["top_priority_match"] is False


def test_grade_response_matches_schema():
    v = Draft202012Validator(json.loads((SCHEMAS / "grade.schema.json").read_text()))
    v.validate(grade(C, extracted=labels("patient_c_plan2_12mo_a1c")))


def test_invalid_extraction_rejected():
    with pytest.raises(GraderError):
        validate_extraction({"actions": [{"order": 1, "action_type": "prescribe_drug_x", "test": None,
                                          "interval_days": None, "source_text": "x"}]})


def test_api_schema_enums_match_grade_schema():
    s = _api_schema()["properties"]["actions"]["items"]["properties"]
    assert set(s["action_type"]["enum"]) == set(grader.ACTION_TYPES)


def test_grade_endpoint_offline():
    r = client.post("/grade", json={"patient": "patient_c", "extracted": labels("patient_c_plan1_misses_kidney")})
    assert r.status_code == 200
    assert by_rule(r.json())["DM_UACR"]["status"] == "missed"
    assert client.post("/grade", json={"patient": "nobody", "clinician_plan": "x"}).status_code == 404


def test_cache_hit_skips_llm(tmp_path, monkeypatch):
    monkeypatch.setattr(grader, "CACHE_PATH", tmp_path / "c.json")
    text = (PLANS / "patient_c_plan1_misses_kidney.txt").read_text()
    grader._cache_store(grader._cache_key(text), labels("patient_c_plan1_misses_kidney"))
    assert grader.extract_actions(text)["actions"][0]["action_type"] == "treatment_adjustment"


@pytest.mark.skipif(not __import__("os").environ.get("ANTHROPIC_API_KEY"), reason="needs ANTHROPIC_API_KEY")
@pytest.mark.parametrize("name", ["patient_c_plan1_misses_kidney", "patient_c_plan2_12mo_a1c"])
def test_live_extraction_gives_same_marks_as_hand_labels(name):
    text = (PLANS / f"{name}.txt").read_text()
    live = grade(C, plan_text=text)
    ref = grade(C, extracted=labels(name))
    assert {k: v["status"] for k, v in by_rule(live).items()} == {k: v["status"] for k, v in by_rule(ref).items()}
