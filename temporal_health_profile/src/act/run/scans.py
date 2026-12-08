"""Post-run prompt scans (designdoc2 section 9): doctor isolation (canary nonces, 40-character substrings),
track boundary (rule ids and rule text in panel-track prompts), and sensitive terms in any prompt (Q9)."""
from __future__ import annotations

import json
import re

PANEL_ROLES = {"doctor", "panel_adjudicator", "person_text", "critic", "patch", "quick_pass"}
DOCTOR_ROLES = {"doctor", "reask"}
SUBSTR = 40


def prompt_text(call: dict) -> str:
    blocks = call["blocks"] if isinstance(call["blocks"], list) else json.loads(call["blocks"] or "[]")
    return (call.get("system") or "") + "\n" + "\n".join(blocks)


def _windows(text: str, n: int = SUBSTR, step: int = 10) -> set[str]:
    t = " ".join(text.split())
    return {t[i:i + n] for i in range(0, max(0, len(t) - n + 1), step)}


def isolation_breaches(calls: list[dict]) -> list[dict]:
    """No doctor prompt (first-pass or re-ask) contains another doctor's nonce or a 40-char substring of another
    doctor's draft, the digest or an adjudicator's output."""
    out = []
    docs = [c for c in calls if c["role"] in DOCTOR_ROLES]
    nonces = {}
    for c in calls:
        if c["role"] == "doctor" and c["meta"].get("nonce"):
            nonces.setdefault(c["meta"]["doctor_id"], set()).add(c["meta"]["nonce"])
    foreign_outputs: dict[str, list[tuple[str, str]]] = {}
    for c in calls:
        if c.get("response") and c["role"] in ("doctor", "panel_adjudicator", "person_text", "final_adjudicator",
                                                "critic", "patch", "reask"):
            foreign_outputs.setdefault(c["meta"].get("doctor_id") or c["role"], []).append(
                (c["response"], " ".join(prompt_text(c).split())))
    for c in docs:
        me = c["meta"].get("doctor_id")
        text = prompt_text(c)
        flat = " ".join(text.split())
        for other, ns in nonces.items():
            if other != me and any(n in text for n in ns):
                out.append({"call_id": c.get("call_id"), "doctor_id": me, "breach": f"nonce of {other}"})
        for src, resps in foreign_outputs.items():
            if src == me:
                continue
            for r, src_prompt in resps:
                # compare against prose fields only (JSON keys and enums are shared vocabulary, not leakage)
                prose = " ".join(str(v) for v in _strings(r) if len(str(v)) >= SUBSTR)
                for w in _windows(prose):
                    # text the source was itself given (e.g. a clinician rule-out in the shared core block) is
                    # shared input echoed back, not that source's output leaking
                    if w in flat and w not in src_prompt:
                        out.append({"call_id": c.get("call_id"), "doctor_id": me, "breach": f"substring of {src} output"})
                        break
    return out


def _strings(raw: str) -> list[str]:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return [raw or ""]
    acc: list[str] = []

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            acc.append(x)

    walk(data)
    return acc


def boundary_breaches(calls: list[dict], rules: list[dict], rule_only_vars: set[str]) -> list[dict]:
    """Panel-track prompts never contain a rule id, a rule's doctor or patient text, or a rules-only variable name
    as a token. Final-adjudicator and re-ask prompts may contain rule text on purpose."""
    out = []
    ids = [r["rule_id"] for r in rules]
    texts = [t for r in rules for t in (r["action_text_doctor"], r["action_text_patient"]) if t]
    for c in calls:
        if c["role"] not in PANEL_ROLES:
            continue
        text = prompt_text(c)
        for rid in ids:
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(rid)}(?![A-Za-z0-9_])", text):
                out.append({"call_id": c.get("call_id"), "role": c["role"], "breach": f"rule id {rid}"})
        for t in texts:
            if t in text:
                out.append({"call_id": c.get("call_id"), "role": c["role"], "breach": f"rule text {t[:40]}"})
        for v in rule_only_vars:
            if re.search(rf"(?<![A-Za-z0-9_.]){re.escape(v)}\s*(>=|<=|==|>|<|=)", text):
                out.append({"call_id": c.get("call_id"), "role": c["role"], "breach": f"rule variable {v}"})
    return out


def sensitive_breaches(calls: list[dict], sensitive: dict) -> list[dict]:
    out = []
    terms = [str(t).lower() for t in (sensitive.get("concepts") or []) + (sensitive.get("values") or [])]
    for c in calls:
        text = prompt_text(c).lower()
        for t in terms:
            if re.search(rf"(?<![a-z0-9_]){re.escape(t)}(?![a-z0-9_])", text):
                out.append({"call_id": c.get("call_id"), "role": c["role"], "breach": f"sensitive term {t}"})
    return out


def rule_only_variables(cfg) -> set[str]:
    """Variable names used by rules that are not also ordinary words a prompt may contain."""
    names = set()
    for vs in cfg.rule_variables.values():
        names |= set(vs)
    return names


def scan_run(store, cfg, run_id: str) -> dict:
    calls = store.calls(run_id)
    return {"isolation": isolation_breaches(calls),
            "boundary": boundary_breaches(calls, cfg.rules, rule_only_variables(cfg)),
            "sensitive": sensitive_breaches(calls, cfg.sensitive)}
