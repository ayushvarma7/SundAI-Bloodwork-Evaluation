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
