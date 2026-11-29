"""FastAPI app: POST /analyze, /grade; GET /rules, /rules/{id}, /patients/demo, /compare/{patient}, /health."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from jsonschema import Draft202012Validator

from .engine import compare_screening, plan
from .grader import GraderError, grade as run_grade
from .normalizer import PanelError
from .rules import REPO, get_rule, load_rules

SCHEMAS = REPO / "schemas"
DEMO_DIR = REPO / "demo" / "patients"

app = FastAPI(title="Bloodwork → Action", version="0.1.0",
              description="Guideline-sourced follow-up plans. Decision support, not a diagnosis.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@lru_cache(maxsize=None)
def validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((SCHEMAS / f"{name}.schema.json").read_text()))


def validate_panel(panel: dict[str, Any]) -> None:
    errors = sorted(validator("panel").iter_errors(panel), key=lambda e: list(e.path))
    if errors:
        raise HTTPException(422, detail=[f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in errors])


def demo_patients() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text()) for p in sorted(DEMO_DIR.glob("*.json"))}


def run_plan(panel: dict[str, Any]) -> dict[str, Any]:
    validate_panel(panel)
    try:
        return plan(panel)
    except PanelError as e:
        raise HTTPException(422, detail=str(e)) from e


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "rules": len(load_rules())}


@app.post("/analyze")
def analyze(panel: dict[str, Any] = Body(...)) -> dict:
    return run_plan(panel)


@app.get("/rules")
def rules() -> list[dict]:
    return [r.to_dict() for r in load_rules()]


@app.get("/rules/{rule_id}")
def rule(rule_id: str) -> dict:
    r = get_rule(rule_id)
    if r is None:
        raise HTTPException(404, f"no rule {rule_id}")
    return r.to_dict()


@app.get("/patients/demo")
def patients_demo() -> dict[str, dict]:
    return demo_patients()


@app.get("/compare/{patient}")
def compare(patient: str) -> dict:
    pts = demo_patients()
    if patient not in pts:
        raise HTTPException(404, f"no demo patient {patient}; have {sorted(pts)}")
    validate_panel(pts[patient])
    return compare_screening(pts[patient])


@app.post("/grade")
def grade(body: dict[str, Any] = Body(...)) -> dict:
    """Body: {panel | patient, clinician_plan, extracted?}. `extracted` skips the LLM (offline/hand labels)."""
    panel = body.get("panel")
    if panel is None and body.get("patient"):
        panel = demo_patients().get(body["patient"])
        if panel is None:
            raise HTTPException(404, f"no demo patient {body['patient']}")
    if panel is None:
        raise HTTPException(422, "need `panel` or `patient`")
    validate_panel(panel)
    try:
        return run_grade(panel, body.get("clinician_plan"), body.get("extracted"))
    except PanelError as e:
        raise HTTPException(422, str(e)) from e
    except GraderError as e:
        raise HTTPException(502 if "Anthropic" in str(e) or "model" in str(e) else 422, str(e)) from e


# ---------------------------------------------------------------- evidence (verified + watch)

import threading as _threading
from datetime import datetime as _dt, timezone as _tz

_JOB: dict[str, Any] = {"status": "idle"}
_JOB_LOCK = _threading.Lock()
SYNC_LIMIT = 5  # up to this many rules answer directly; more run in the background


@app.get("/evidence/latest")
def evidence_latest() -> dict:
    """Status of the background check (idle / running with done/total / done / error) and the latest result.
    Falls back to the last saved result on disk when no job ran since the server started."""
    from .evidence_watch import CACHE
    out = dict(_JOB)
    if out.get("status") == "idle" and CACHE.exists():
        out.update(status="done", result=json.loads(CACHE.read_text()), source="saved result")
    return out


@app.get("/evidence/{rule_id}")
def evidence_for_rule(rule_id: str) -> dict:
    """Reviewed papers behind a rule (evidence/papers.csv)."""
    import csv as _csv
    if get_rule(rule_id) is None:
        raise HTTPException(404, f"no rule {rule_id}")
    path = REPO / "evidence" / "papers.csv"
    rows = [r for r in _csv.DictReader(open(path, newline=""))
            if rule_id in r["rule_ids"].split(";")] if path.exists() else []
    return {"rule_id": rule_id, "papers": rows}


def _run_job(ids, days, limit, ada) -> None:
    from .evidence_watch import WatchError, check, write_report

    def progress(done, total):
        _JOB.update(done=done, total=total)
    try:
        result = check(ids, days, limit, ada, progress=progress)
        write_report(result)
        _JOB.update(status="done", finished_at=_dt.now(_tz.utc).isoformat(timespec="seconds"), result=result)
    except (WatchError, Exception) as e:  # never leave the job stuck in "running"
        _JOB.update(status="error", error=str(e))


@app.post("/evidence/check")
def evidence_check(body: dict[str, Any] = Body(default={})) -> Any:
    """Search PubMed for NEW evidence, check the ADA edition, fetch PubChem records. Reports only; changes nothing.
    Body: {"rule_ids": [...], "days": 365, "limit": 8, "ada": true}. Up to 5 rules answer directly; more (or all,
    when rule_ids is omitted) run in the background: the reply is 202 and GET /evidence/latest shows progress."""
    from fastapi.responses import JSONResponse

    from .evidence_watch import WatchError, check, queries
    ids = body.get("rule_ids") or None
    if ids:
        unknown = [r for r in ids if get_rule(r) is None]
        if unknown:
            raise HTTPException(404, f"unknown rule(s): {unknown}")
    days, limit, ada = int(body.get("days", 365)), int(body.get("limit", 8)), bool(body.get("ada", True))
    if ids and len(ids) <= SYNC_LIMIT:
        try:
            return check(ids, days, limit, ada)
        except WatchError as e:
            raise HTTPException(502, str(e)) from e
    with _JOB_LOCK:
        if _JOB.get("status") != "running":
            total = len(ids or queries())
            _JOB.clear()
            _JOB.update(status="running", started_at=_dt.now(_tz.utc).isoformat(timespec="seconds"), done=0, total=total)
            snapshot = dict(_JOB)
            _threading.Thread(target=_run_job, args=(ids, days, limit, ada), daemon=True).start()
        else:
            snapshot = {k: v for k, v in _JOB.items() if k != "result"}
    return JSONResponse(status_code=202, content=snapshot | {"poll": "GET /evidence/latest"})


@app.get("/guidelines/ada")
def guidelines_ada() -> dict:
    """Is a newer ADA Standards of Care edition out than the one the rule table cites?"""
    from .evidence_watch import WatchError, ada_check
    try:
        return ada_check()
    except WatchError as e:
        raise HTTPException(502, str(e)) from e
