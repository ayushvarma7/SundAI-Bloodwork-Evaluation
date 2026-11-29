"""Validate every file in contracts/examples/ against contracts/openapi.yaml.
Run from repo root:  uv run --with pyyaml --with jsonschema python contracts/validate_examples.py
"""
import json, pathlib, yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
root=pathlib.Path(__file__).resolve().parent
spec=yaml.safe_load((root/"openapi.yaml").read_text())
reg=Registry().with_resource("urn:api", Resource.from_contents(spec, default_specification=__import__("referencing.jsonschema").jsonschema.DRAFT202012))
def check(fname, ref, array=False):
    data=json.loads((root/"examples"/fname).read_text())
    schema={"$ref":f"urn:api#/components/schemas/{ref}"}
    if array: schema={"type":"array","items":schema}
    errs=list(Draft202012Validator(schema, registry=reg).iter_errors(data))
    print(("OK  " if not errs else "FAIL"), fname, ref, *(f"\n   {e.json_path}: {e.message[:120]}" for e in errs[:5]))
    return not errs
pairs=[("health.json","Health",0),("documents.json","DocumentSummary",1),("chunk.json","Chunk",0),("search_request.json","SearchRequest",0),("search_hits.json","SearchHit",1),
("ingest_response.json","IngestResponse",0),("cases.json","CaseSummary",1),("case.json","PatientCase",0),("analysis.json","Analysis",0),("doctors.json","Doctor",1),
("evaluation_request.json","EvaluationRequest",0),("evaluation_started.json","EvaluationRunSummary",0),("evaluations.json","EvaluationRunSummary",1),
("evaluation_running.json","EvaluationRun",0),("evaluation_done.json","EvaluationRun",0)]
ok=all([check(*p) for p in pairs])
# every $ref resolves
s=(root/"openapi.yaml").read_text()
import re
refs=set(re.findall(r'#/components/(schemas|responses|parameters)/(\w+)',s))
missing=[r for r in refs if r[1] not in spec["components"][r[0]]]
print("unresolved refs:",missing); print("ALL OK" if ok and not missing else "PROBLEMS")
