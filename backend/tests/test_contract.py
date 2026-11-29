"""Every response must validate against contracts/openapi.yaml."""
import json
import time

import pytest
import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from .conftest import REPO

SPEC = yaml.safe_load((REPO / "contracts" / "openapi.yaml").read_text())
REG = Registry().with_resource("urn:api", Resource.from_contents(SPEC, default_specification=DRAFT202012))
EXAMPLES = REPO / "contracts" / "examples"


def assert_schema(data, name, array=False):
    schema = {"$ref": f"urn:api#/components/schemas/{name}"}
    if array:
        schema = {"type": "array", "items": schema}
    errors = list(Draft202012Validator(schema, registry=REG).iter_errors(data))
    assert not errors, "\n".join(f"{e.json_path}: {e.message}" for e in errors[:10])


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert_schema(r.json(), "Health")
    assert r.json()["index_ready"] is True


def test_doctors_match_contract_example(client):
    r = client.get("/api/doctors")
    assert_schema(r.json(), "Doctor", array=True)
    assert r.json() == json.loads((EXAMPLES / "doctors.json").read_text())


@pytest.mark.parametrize("name", ["case_input_canonical.json", "case_input_freeform.json"])
def test_ingest_examples(client, name):
    r = client.post("/api/cases", content=(EXAMPLES / name).read_bytes(),
                    headers={"content-type": "application/json"})
    assert r.status_code == 201, r.text
    assert_schema(r.json(), "IngestResponse")


def test_cases(client):
    r = client.get("/api/cases")
    assert_schema(r.json(), "CaseSummary", array=True)
    assert {"demo-a", "demo-b", "demo-c"} <= {c["case_id"] for c in r.json()}
    assert_schema(client.get("/api/cases/demo-a").json(), "PatientCase")


def test_analyze(client):
    r = client.post("/api/cases/demo-a/analyze")
    assert r.status_code == 200, r.text
    assert_schema(r.json(), "Analysis")
    assert r.json()["validation"]["citation_validity"] == 1.0
    assert_schema(client.get("/api/cases/demo-a/analysis").json(), "Analysis")


def test_corpus(client):
    assert_schema(client.get("/api/corpus/documents").json(), "DocumentSummary", array=True)
    r = client.post("/api/corpus/search", json={"query": "HbA1c 6.5 repeat testing", "k": 3})
    assert_schema(r.json(), "SearchHit", array=True)
    assert r.json()[0]["chunk"]["chunk_id"] == "DOC1:p2:c0"
    assert_schema(client.get("/api/corpus/chunks/DOC2:p4:c1").json(), "Chunk")


def test_evaluation_run(client):
    r = client.post("/api/evaluations", json={"case_ids": ["demo-a", "demo-c"]})
    assert r.status_code == 202, r.text
    assert_schema(r.json(), "EvaluationRunSummary")
    run_id = r.json()["run_id"]
    for _ in range(100):
        run = client.get(f"/api/evaluations/{run_id}").json()
        if run["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert run["status"] == "done", run["errors"]
    assert_schema(run, "EvaluationRun")
    assert len(run["report"]["leaderboard"]) == 5
    assert_schema(client.get("/api/evaluations").json(), "EvaluationRunSummary", array=True)


@pytest.mark.parametrize("path", ["/api/cases/nope", "/api/cases/nope/analysis", "/api/corpus/chunks/nope",
                                  "/api/evaluations/nope", "/api/corpus/documents/nope/pdf"])
def test_404_shape(client, path):
    r = client.get(path)
    assert r.status_code == 404
    assert_schema(r.json(), "Error")


def test_bad_requests(client):
    assert client.post("/api/cases", content=b"{not json", headers={"content-type": "application/json"}).status_code == 400
    assert client.post("/api/cases", json={"foo": "bar"}).status_code == 400
    assert client.post("/api/evaluations", json={"case_ids": ["nope"]}).status_code == 400
    r = client.post("/api/corpus/documents", files={"file": ("x.pdf", b"not a pdf", "application/pdf")})
    assert r.status_code == 400
