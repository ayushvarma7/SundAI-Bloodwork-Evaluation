"""The app's /analyze runs the deterministic guideline rules (rules/rule_table.csv)."""
import json

from .conftest import REPO


def rule_ids(analysis):
    return {r.strip() for a in analysis["plan"]["actions"]
            for r in a["rationale"].removeprefix("Rule ").split(" (")[0].split(",")}


def test_demo_a_undiagnosed_diabetes_range(client):
    a = client.post("/api/cases/demo-a/analyze").json()
    assert a["model"].startswith("rules:")
    assert "DM_RANGE_BOTH" in rule_ids(a)                     # A1c 7.1 + FPG 142, not diagnosed
    assert a["plan"]["actions"][0]["priority"] == "high"
    assert a["usage"]["calls"] == 0                            # no LLM call


def test_demo_c_known_diabetes_kidney(client):
    a = client.post("/api/cases/demo-c/analyze").json()
    ids = rule_ids(a)
    assert {"DM_A1C_ABOVE_GOAL", "DM_UACR"} <= ids              # A1c 8.4, UACR 45, age 61
    keys = {f'{x["action_type"]}:{x["target"]}' for x in a["plan"]["actions"]}
    assert "REPEAT_TEST:uacr" in keys


def test_synthetic_progression_rules_change_over_time(client):
    cases = json.loads((REPO / "data" / "synthetic" / "patients.json").read_text())["cases"]
    series = [c for c in cases if c["series_id"] == "syn-normal_pre_dm-01"]
    r = client.post("/api/cases", json={"cases": series})
    assert r.status_code == 201
    path = [rule_ids(client.post(f"/api/cases/{c['case_id']}/analyze").json()) for c in series]
    assert not path[0] & {"PRE_A1C", "DM_RANGE_BOTH", "DM_RANGE_A1C"}   # normal
    assert "PRE_A1C" in path[1]                                          # prediabetes
    assert path[2] & {"DM_RANGE_BOTH", "DM_DISCORDANT", "DM_RANGE_A1C"}  # diabetes range, undiagnosed
    assert "DM_A1C_AT_GOAL" in path[3]                                   # diagnosed, A1c 6.9


def test_overtreatment_flagged_in_older_adult(client):
    cases = json.loads((REPO / "data" / "synthetic" / "patients.json").read_text())["cases"]
    last = [c for c in cases if c["series_id"] == "syn-overtreated_elderly-01"][-1]   # A1c 5.6, insulin + SU
    client.post("/api/cases", json={"cases": [last]})
    assert "DM_OVERTREATMENT" in rule_ids(client.post(f"/api/cases/{last['case_id']}/analyze").json())
