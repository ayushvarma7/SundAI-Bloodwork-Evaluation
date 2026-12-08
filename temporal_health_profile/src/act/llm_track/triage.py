"""Triage from the data only (designdoc2 P2-5, Q6). The signature takes the snapshot's slice facts, concept
metadata, cards and baseline results, never a RulesResult: routing can't depend on fired rules."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from accum import units
from accum.models import utc
from act.context.matcher import hpo_codes
from act.llm_track.expr import evaluate

INFERRED = {"hypothesis", "plan", "question", "imputed"}
_NUM = r"(-?\d+(?:\.\d+)?)"


def parse_range(text: str | None) -> tuple[float | None, float | None] | None:
    """'4.0–5.6 %' -> (4.0, 5.6); '<3.0 mmol/L' -> (None, 3.0); '>40' -> (40, None). None if unparseable."""
    if not text:
        return None
    t = text.replace("≤", "<").replace("≥", ">").replace("–", "-").replace("—", "-").strip()
    m = re.match(rf"^\s*{_NUM}\s*-\s*{_NUM}", t)
    if m:
        return float(m.group(1)), float(m.group(2))
    m = re.match(rf"^\s*<=?\s*{_NUM}", t)
    if m:
        return None, float(m.group(1))
    m = re.match(rf"^\s*>=?\s*{_NUM}", t)
    if m:
        return float(m.group(1)), None
    return None


def out_of_range(f: dict) -> bool | None:
    """Against the source's own reference range, in the source's unit. None when there is no usable range."""
    rng = parse_range(f.get("reference_range"))
    if rng is None:
        return None
    try:
        v = float(f["original_value"]) if f.get("original_value") not in (None, "") else float(f["value"])
    except (TypeError, ValueError):
        return None
    if f.get("original_value") in (None, "") and f.get("original_unit") is None:
        pass
    lo, hi = rng
    return (lo is not None and v < lo) or (hi is not None and v > hi)


@dataclass
class TriageResult:
    flags: dict
    mode: str
    depth: str
    out_of_range: dict = field(default_factory=dict)   # concept -> [fact ids out of range]
    symptoms: list[str] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)


def triage(facts: list[dict], concepts: dict[str, dict], cards: list[str], baseline: dict[str, dict],
           rare: list[dict], cfg_triage: dict, *, valid_at: datetime, last_run_at: datetime | None = None) -> TriageResult:
    sig = cfg_triage["signals"]
    ev = [f for f in facts if f.get("kind") not in INFERRED and f.get("subject", "patient") == "patient"]
    at = utc(valid_at)
    # out of range, per concept
    oor: dict[str, list[dict]] = {}
    latest: dict[str, dict] = {}
    for f in ev:
        if f.get("kind") != "measurement" or not f.get("valid_from"):
            continue
        cid = f["concept_id"]
        if cid not in latest or utc(f["valid_from"]) >= utc(latest[cid]["valid_from"]):
            latest[cid] = f
        if out_of_range(f):
            oor.setdefault(cid, []).append(f)
    latest_oor = {cid for cid, f in latest.items() if out_of_range(f)}
    ca = sig["confirmed_abnormal"]
    window = timedelta(days=int(ca.get("within_days", 365)))
    confirmed = {cid for cid, fs in oor.items()
                 if len([f for f in fs if at - utc(f["valid_from"]) <= window]) >= int(ca.get("min_occurrences", 2))}
    beyond = {cid for cid, b in baseline.items() if b["status"] == "beyond_own_variation"}
    # symptoms: configured symptom concepts or HPO-coded findings, recorded since the last run
    sym_concepts = set(cfg_triage.get("symptom_concepts", []))
    findings = [f for f in ev if f.get("assertion") == "present" and hpo_codes(f, concepts)]
    syms = [f for f in ev if f.get("assertion") == "present"
            and (f["concept_id"] in sym_concepts or hpo_codes(f, concepts))]
    if last_run_at is not None:
        new_syms = [f for f in syms if utc(f["recorded_at"]) > utc(last_run_at)]
    else:  # first run: only symptoms that started in the last 90 days count as new
        new_syms = [f for f in syms if f.get("valid_from") and at - utc(f["valid_from"]) <= timedelta(days=90)]
    uc = sig["unexplained_cluster"]
    codes = {c for f in findings for c in hpo_codes(f, concepts)}
    # persistence: when a finding was observed (valid_from), else when it was first documented (recorded_at)
    dates = [utc(f.get("valid_from") or f["recorded_at"]) for f in findings if f.get("valid_from") or f.get("recorded_at")]
    span = (max(dates) - min(dates)).days if len(dates) >= 2 else 0
    top = rare[0]["score"] if rare else 0.0
    unexplained = (len(codes) >= int(uc["min_findings"]) and top >= float(uc["min_rare_score"])
                   and span >= int(uc["persist_days"]))
    cm = set(sig.get("cardiometabolic_concepts", []))
    # family history (PR-012): relatives' facts are read for this flag only; every other signal above uses the
    # person's own facts (ev), so a relative's lab or symptom never makes the person's flags fire.
    rel = {str(r).strip().lower() for r in (sig.get("family_history") or {}).get("relations", [])}
    family = [f for f in facts if f.get("subject") == "family_member" and f.get("assertion") == "present"
              and f.get("kind") not in INFERRED and str(f.get("relation") or "").strip().lower() in rel]
    flags = {
        "any_out_of_range": bool(latest_oor),
        "confirmed_abnormal": bool(confirmed),
        "any_rcv": bool(beyond),
        "rcv_clinical": bool(beyond & latest_oor),
        "new_symptoms": bool(new_syms),
        "unexplained_cluster": unexplained,
        "cardiometabolic_signal": bool((latest_oor | beyond | confirmed) & cm),
        "has_goals": any(f["concept_id"] == "c.goal" and f.get("assertion") == "present" for f in ev),
        "family_history": bool(family),
    }
    env = {"flags": flags}
    clinical = evaluate(cfg_triage["mode"]["clinical_if"], env)
    env["mode_clinical"] = clinical
    if evaluate(cfg_triage["mode"]["mixed_if"], env):
        mode = "mixed"
    elif clinical:
        mode = "clinical"
    else:
        mode = cfg_triage["mode"].get("else", "wellness")
    env["mode"] = mode
    # full is checked first: an unexplained cluster can exist with every lab in range and no new symptom, and
    # it must never be routed to the quick pass (no zebra seat without a panel).
    if evaluate(cfg_triage["depth"]["full_if"], env):
        depth = "full"
    elif evaluate(cfg_triage["depth"]["quick_if"], env):
        depth = "quick"
    else:
        depth = cfg_triage["depth"].get("else", "small")
    return TriageResult(flags=flags, mode=mode, depth=depth,
                        out_of_range={c: [f["fact_id"] for f in fs] for c, fs in oor.items()},
                        symptoms=[f["fact_id"] for f in new_syms], findings=[f["fact_id"] for f in findings])
