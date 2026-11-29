"""Grader: Claude extracts structured actions from a clinician's free-text plan; a deterministic
comparison against the rule engine's plan marks each item matched / missed / extra / interval_mismatch.

The LLM only extracts. It never creates actions, scores, or citations.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from .engine import DISCLAIMER, plan
from .rules import REPO, load_rules

MODEL = "claude-sonnet-5-5"
PROMPT_VERSION = "v3"
CACHE_PATH = Path(os.environ.get("GRADER_CACHE", REPO / "backend" / ".cache" / "extractions.json"))
_lock = threading.Lock()

GRADE_SCHEMA = json.loads((REPO / "schemas" / "grade.schema.json").read_text())
ACTION_TYPES: list[str] = GRADE_SCHEMA["$defs"]["action_type"]["enum"]
TESTS: list[str] = [t for t in GRADE_SCHEMA["$defs"]["test"]["enum"] if t is not None]


class GraderError(RuntimeError):
    pass


# ---------------------------------------------------------------- extraction (LLM)

VOCAB_HELP = {
    "urgent_contact": "contact the patient / be seen within days because values are dangerously high",
    "diagnostic_visit": "schedule a visit to discuss or confirm a possible new diabetes diagnosis",
    "repeat_test": "repeat a lab to confirm an abnormal result (set test)",
    "lifestyle_program": "diet/exercise/weight-loss counselling or a diabetes prevention (DPP) program",
    "metformin_prevention": "consider metformin to prevent diabetes in someone without diabetes",
    "rescreen": "rescreen for diabetes later after a normal result (e.g. in 3 years)",
    "treatment_adjustment": "intensify, reduce (deintensify), change, or discuss diabetes treatment",
    "ask_a1c_goal": "set, confirm, or individualize the patient's HbA1c goal",
    "routine_retest": "routine monitoring recheck of a lab in known diabetes (e.g. A1c in 3 or 6 months; set test)",
    "order_test": "order a test that was not done (set test)",
    "kidney_protection": "discuss kidney-protective treatment or nephroprotection",
    "kidney_evaluation": "evaluate reduced kidney function / refer to nephrology",
    "statin_start": "start or discuss starting a statin / cholesterol medicine",
    "statin_intensify": "increase statin intensity or add lipid-lowering therapy",
    "bp_management": "address blood pressure: discuss, start, or adjust BP treatment, home BP monitoring",
    "tg_evaluation": "evaluate very high triglycerides / secondary causes",
    "liver_evaluation": "assess fatty liver / liver fibrosis (FIB-4, elastography, ELF test) or refer to hepatology",
    "other": "any action that fits none of the above (e.g. continue current meds, eye exam, foot exam, vaccines)",
}

SYSTEM_PROMPT = f"""You convert a clinician's free-text follow-up plan into structured actions.

Rules:
- Extract only actions the text explicitly states. Do not add actions the clinician did not write, even if clinically appropriate.
- One entry per distinct action, in the order they appear (order starts at 1). If one sentence contains two actions (e.g. "intensify therapy and recheck A1c in 3 months"), emit two entries.
- action_type must be one of the vocabulary items below. Use "other" when nothing fits.
- test: the lab or measurement the action concerns, from {TESTS}, or null. Use "kidney_panel" when both urine albumin and creatinine/eGFR are meant; "uacr" for urine albumin / microalbumin / ACR; "egfr" for creatinine/eGFR alone.
- interval_days: when the action should happen, converted to days (1 week = 7, 1 month = 30, 3 months = 90, 6 months = 180, 1 year / 12 months / annually = 365). Use the midpoint of a range. "Next visit", "soon", or no timing given: null.
- source_text: the exact span from the plan that supports the entry, copied verbatim.

Vocabulary:
""" + "\n".join(f"- {k}: {v}" for k, v in VOCAB_HELP.items())


def _api_schema() -> dict:
    """Extraction schema in the form structured outputs accept (inlined, no $ref)."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["actions"],
        "properties": {
            "actions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["order", "action_type", "test", "interval_days", "source_text"],
                    "properties": {
                        "order": {"type": "integer"},
                        "action_type": {"type": "string", "enum": ACTION_TYPES},
                        "test": {"anyOf": [{"type": "string", "enum": TESTS}, {"type": "null"}]},
                        "interval_days": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                        "source_text": {"type": "string"},
                    },
                },
            }
        },
    }


@lru_cache(maxsize=1)
def extraction_validator() -> Draft202012Validator:
    schema = {"$schema": GRADE_SCHEMA["$schema"], "$defs": GRADE_SCHEMA["$defs"], "$ref": "#/$defs/extraction"}
    return Draft202012Validator(schema)


def validate_extraction(data: Any) -> dict:
    errors = list(extraction_validator().iter_errors(data))
    if errors:
        raise GraderError("extraction failed schema validation: " + "; ".join(e.message for e in errors[:5]))
    return data


def _cache_key(text: str) -> str:
    return hashlib.sha256(f"{MODEL}|{PROMPT_VERSION}|{text.strip()}".encode()).hexdigest()


def _cache_load() -> dict:
    try:
        return json.loads(CACHE_PATH.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _cache_store(key: str, value: dict) -> None:
    with _lock:
        data = _cache_load()
        data[key] = value
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(data, indent=1, sort_keys=True))


def extract_actions(plan_text: str, use_cache: bool = True) -> dict:
    """Call Claude to extract actions; validated against grade.schema.json $defs/extraction.

    claude-sonnet-5-5 rejects non-default temperature, so determinism comes from structured outputs
    over a fixed vocabulary, low effort, schema validation, and a content-hash cache.
    """
    if not plan_text or not plan_text.strip():
        raise GraderError("empty clinician plan")
    key = _cache_key(plan_text)
    if use_cache:
        hit = _cache_load().get(key)
        if hit is not None:
            return validate_extraction(hit)

    import anthropic

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    try:
        resp = client.beta.messages.create(
            model=MODEL,
            max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM_PROMPT,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": _api_schema()}},
            messages=[{"role": "user", "content": f"<clinician_plan>\n{plan_text.strip()}\n</clinician_plan>"}],
        )
    except anthropic.AuthenticationError as e:
        raise GraderError("Anthropic authentication failed; set ANTHROPIC_API_KEY") from e
    except anthropic.RateLimitError as e:
        raise GraderError("Anthropic rate limit; retry shortly") from e
    except anthropic.APIStatusError as e:
        raise GraderError(f"Anthropic API error {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise GraderError("could not reach the Anthropic API") from e

    if resp.stop_reason == "refusal":
        raise GraderError("model declined to extract this plan")
    if resp.stop_reason == "max_tokens":
        raise GraderError("extraction truncated (max_tokens)")
    text = next((b.text for b in resp.content if b.type == "text"), None)
    if text is None:
        raise GraderError("no text block in model response")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise GraderError(f"model returned invalid JSON: {e}") from e
    data["actions"] = sorted(data["actions"], key=lambda a: a["order"])
    validate_extraction(data)
    _cache_store(key, data)
    return data


# ---------------------------------------------------------------- comparison (deterministic)

def tolerance_days(reference_days: int) -> int:
    return max(round(0.25 * reference_days), 14)


def _test_ok(ext_test: str | None, ref_tests: set[str]) -> bool:
    concrete = ref_tests - {"*"}
    if not concrete:
        return True
    if ext_test is None:
        return "*" in ref_tests
    return ext_test in concrete


def _matches(item: dict, ref: dict) -> bool:
    return item["action_type"] in ref["action_types"] and _test_ok(item["test"], ref["tests"])


def _supporting_rule(item: dict) -> str | None:
    """A rule in the table that would support this action, even if it did not fire."""
    for r in load_rules():
        if item["action_type"] in r.action_types and _test_ok(item["test"], set(r.tests)):
            return r.rule_id
    return None


def compare(reference_plan: dict, extraction: dict) -> dict:
    rules = {r.rule_id: r for r in load_rules()}
    refs = []
    for a in reference_plan["actions"]:
        types, tests = set(), set()
        for rid in a["rule_ids"]:
            types |= set(rules[rid].action_types)
            tests |= set(rules[rid].tests)
        refs.append({**a, "action_types": types, "tests": tests})

    ext = [x for x in extraction["actions"] if x["action_type"] != "other"]
    others = [x for x in extraction["actions"] if x["action_type"] == "other"]
    matched_by: dict[int, list[dict]] = {i: [] for i in range(len(refs))}
    item_refs: dict[int, list[int]] = {}
    for j, item in enumerate(ext):
        hits = [i for i, ref in enumerate(refs) if _matches(item, ref)]
        item_refs[j] = hits
        for i in hits:
            matched_by[i].append(item)

    items = []
    for i, ref in enumerate(refs):
        cites = ref["citations"]
        base = {
            "rule_id": ref["rule_ids"][0],
            "rule_ids": ref["rule_ids"],
            "reference_action": ref["action"],
            "priority": ref["priority"],
            "reference_interval_days": ref["retest_days"],
            "tolerance_days": tolerance_days(ref["retest_days"]),
            "citation": cites[0] if cites else None,
            "citations": cites,
        }
        hits = matched_by[i]
        if not hits:
            items.append({**base, "status": "missed", "action_type": None, "test": None,
                          "clinician_interval_days": None, "source_text": None,
                          "note": "Guideline action not addressed in the clinician plan."})
            continue
        timed = [h for h in hits if h["interval_days"] is not None]
        tol = base["tolerance_days"]
        within = [h for h in timed if abs(h["interval_days"] - ref["retest_days"]) <= tol]
        if within or not timed:
            h = within[0] if within else hits[0]
            note = "Matches the guideline action." if within else "Matches; no interval stated."
            items.append({**base, "status": "matched", "action_type": h["action_type"], "test": h["test"],
                          "clinician_interval_days": h["interval_days"], "source_text": h["source_text"], "note": note})
        else:
            h = min(timed, key=lambda x: abs(x["interval_days"] - ref["retest_days"]))
            items.append({**base, "status": "interval_mismatch", "action_type": h["action_type"], "test": h["test"],
                          "clinician_interval_days": h["interval_days"], "source_text": h["source_text"],
                          "note": f"Interval {h['interval_days']} d is outside {ref['retest_days']} ± {tol} d."})

    for j, item in enumerate(ext):
        if item_refs[j]:
            continue
        rid = _supporting_rule(item)
        note = (f"No rule fired for this panel (closest rule: {rid})." if rid
                else "No guideline rule in our table supports this action.")
        items.append({"status": "extra", "rule_id": None, "action_type": item["action_type"], "test": item["test"],
                      "reference_interval_days": None, "clinician_interval_days": item["interval_days"],
                      "tolerance_days": None, "source_text": item["source_text"], "citation": None,
                      "note": note + " Flagged, not marked wrong."})
    for item in others:
        items.append({"status": "extra", "rule_id": None, "action_type": "other", "test": item["test"],
                      "reference_interval_days": None, "clinician_interval_days": item["interval_days"],
                      "tolerance_days": None, "source_text": item["source_text"], "citation": None,
                      "note": "Outside our rule vocabulary. Flagged, not marked wrong."})

    # top priority: clinician's first actionable item vs our top priority tier
    top_prio = refs[0]["priority"] if refs else None
    top_tier = [rid for r in refs if r["priority"] == top_prio for rid in r["rule_ids"]]
    first = min(range(len(ext)), key=lambda j: ext[j]["order"]) if ext else None
    first_rules = [rid for i in item_refs.get(first, []) for rid in refs[i]["rule_ids"]] if first is not None else []

    counts = {s: sum(1 for x in items if x["status"] == s) for s in ("matched", "missed", "extra", "interval_mismatch")}
    denom = counts["matched"] + counts["missed"] + counts["interval_mismatch"]
    return {
        "extracted": extraction,
        "items": items,
        "top_priority_match": bool(set(first_rules) & set(top_tier)),
        "reference_top_rule_ids": top_tier,
        "clinician_first_rule_ids": first_rules,
        "summary": {**counts, "score": round(counts["matched"] / denom, 3) if denom else 1.0},
        "disclaimer": DISCLAIMER,
    }


def grade(panel: dict, plan_text: str | None = None, extracted: dict | None = None) -> dict:
    """Grade a clinician plan. Pass `extracted` to skip the LLM (offline / hand-labeled)."""
    if extracted is None:
        if plan_text is None:
            raise GraderError("need clinician_plan text or extracted actions")
        extracted = extract_actions(plan_text)
    else:
        validate_extraction(extracted)
    reference = plan(panel)
    out = compare(reference, extracted)
    out["reference_plan"] = reference
    return out
