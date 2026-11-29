"""Hit every endpoint of a running backend and validate each response against contracts/openapi.yaml.

Run from repo root (backend on :8000):  backend/.venv/bin/python contracts/check_live.py [base_url]
Note: it creates one case, one analysis and one evaluation run on the target backend.
"""
import json
import pathlib
import sys
import time
import urllib.request

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
root = pathlib.Path(__file__).resolve().parent
spec = yaml.safe_load((root / "openapi.yaml").read_text())
reg = Registry().with_resource("urn:api", Resource.from_contents(spec, default_specification=DRAFT202012))
failures = 0


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.status, json.loads(r.read())


def check(label, method, path, ref, array=False, body=None):
    global failures
    try:
        status, data = call(method, path, body)
    except Exception as e:
        failures += 1
        print(f"FAIL {label}: {e}")
        return None
    schema = {"$ref": f"urn:api#/components/schemas/{ref}"}
    if array:
        schema = {"type": "array", "items": schema}
    errs = list(Draft202012Validator(schema, registry=reg).iter_errors(data))
    failures += bool(errs)
    print(("OK  " if not errs else "FAIL"), f"{method:4} {path} → {ref}{'[]' if array else ''} ({status})",
          *(f"\n     {e.json_path}: {e.message[:140]}" for e in errs[:5]))
    return data


check("health", "GET", "/api/health", "Health")
docs = check("documents", "GET", "/api/corpus/documents", "DocumentSummary", True)
hits = check("search", "POST", "/api/corpus/search", "SearchHit", True, {"query": "HbA1c 6.5% repeat test", "k": 5})
if hits:
    check("chunk", "GET", f"/api/corpus/chunks/{hits[0]['chunk']['chunk_id']}", "Chunk")
ingest = check("ingest", "POST", "/api/cases", "IngestResponse",
               body=json.loads((root / "examples" / "case_input_canonical.json").read_text()) | {"case_id": "contract-check"})
cases = check("cases", "GET", "/api/cases", "CaseSummary", True)
case_id = "contract-check"
check("case", "GET", f"/api/cases/{case_id}", "PatientCase")
check("analyze", "POST", f"/api/cases/{case_id}/analyze", "Analysis")
check("analysis", "GET", f"/api/cases/{case_id}/analysis", "Analysis")
check("doctors", "GET", "/api/doctors", "Doctor", True)
run = check("start eval", "POST", "/api/evaluations", "EvaluationRunSummary",
            body={"case_ids": [case_id], "doctor_ids": None, "include_judge": True, "include_consensus": True})
check("evaluations", "GET", "/api/evaluations", "EvaluationRunSummary", True)
if run:
    for _ in range(300):
        _, r = call("GET", f"/api/evaluations/{run['run_id']}")
        if r["status"] in ("done", "error"):
            break
        time.sleep(2)
    check("eval run", "GET", f"/api/evaluations/{run['run_id']}", "EvaluationRun")
    print("     run status:", r["status"], "| report:", "yes" if r.get("report") else "no", "| errors:", r.get("errors"))

print("\nALL OK" if not failures else f"\n{failures} FAILURE(S)")
sys.exit(1 if failures else 0)
