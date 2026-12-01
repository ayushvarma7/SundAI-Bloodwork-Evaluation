"""A clinician's review is saved per run case, validated, and served back in the contract shape."""
import time

from .test_contract import assert_schema


def _done_run(client):
    run_id = client.post("/api/evaluations", json={"case_ids": ["demo-a"]}).json()["run_id"]
    for _ in range(100):
        run = client.get(f"/api/evaluations/{run_id}").json()
        if run["status"] in ("done", "error"):
            return run
        time.sleep(0.1)
    raise AssertionError("run did not finish")


def test_clinician_review_roundtrip(client):
    run = _done_run(client)
    run_id, case_id = run["run_id"], run["cases"][0]["case_id"]
    url = f"/api/evaluations/{run_id}/cases/{case_id}/clinician"
    assert client.get(url).status_code == 404

    body = {
        "reviewer": "Dr. Test",
        "actions": [{"action_type": "REPEAT_TEST", "target": "hba1c", "timeframe_days": 90, "priority": "high"}],
        "ratings": [{"plan_id": "d1_guideline", "score": 4}, {"plan_id": "consensus", "score": 5, "comment": "good"}],
        "notes": "Would repeat A1c first.",
    }
    r = client.put(url, json=body)
    assert r.status_code == 200, r.text
    assert_schema(r.json(), "ClinicianReview")
    got = client.get(url).json()
    assert got["reviewer"] == "Dr. Test" and got["actions"][0]["timeframe_days"] == 90
    assert_schema(client.get(f"/api/evaluations/{run_id}/clinician").json(), "ClinicianReview", array=True)

    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404


def test_clinician_review_rejects_bad_input(client):
    run = _done_run(client)
    run_id, case_id = run["run_id"], run["cases"][0]["case_id"]
    url = f"/api/evaluations/{run_id}/cases/{case_id}/clinician"
    assert client.put(url, json={"reviewer": "x", "ratings": [{"plan_id": "nobody", "score": 3}]}).status_code == 422
    assert client.put(url, json={"reviewer": "x", "ratings": [{"plan_id": "d1_guideline", "score": 9}]}).status_code == 422
    assert client.put(f"/api/evaluations/{run_id}/cases/not-in-run/clinician", json={"reviewer": "x"}).status_code == 404
    assert client.put("/api/evaluations/nope/cases/x/clinician", json={"reviewer": "x"}).status_code == 404
