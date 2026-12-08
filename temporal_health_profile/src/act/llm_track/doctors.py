"""Doctor runner: isolated, in parallel (designdoc2 P2-7, section 9.2).

One API call per seated doctor, each a fresh message list (one system message, one user message with blocks), no
shared conversation. Drafts are validated with jsonschema against the dynamic draft schema plus the persona's caps.
A failing draft gets ONE repair call to the same doctor, containing only that doctor's own prompt, its own
invalid output and the validation errors. Still failing: the seat abstains. Citations outside the doctor's own
manifest are removed and logged; more than two removed marks the draft low_trust. The nonce must be echoed.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import jsonschema

from act.config_loader import api_schema, persona_schema
from act.llm.client import LLMRequest
from act.llm_track.prompts import Prompt, build_doctor_prompt


@dataclass
class DraftResult:
    doctor_id: str
    seat: int
    prompt: Prompt
    draft: dict | None = None
    status: str = "ok"                    # ok | low_trust | abstained
    reasons: list[str] = field(default_factory=list)
    cite_violations: list[dict] = field(default_factory=list)
    repaired: bool = False


def _errors(data, schema) -> list[str]:
    if data is None:
        return ["output was not valid JSON"]
    v = jsonschema.Draft202012Validator(schema)
    return [f"{'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}" for e in v.iter_errors(data)][:10]


def _request(prompt: Prompt, tier: str, schema: dict, pass_no: int, mode: str, extra_block: str | None = None,
             repair: bool = False) -> LLMRequest:
    blocks = list(prompt.blocks) + ([extra_block] if extra_block else [])
    return LLMRequest(role="doctor", tier=tier, system=prompt.system, blocks=blocks, schema=api_schema(schema),
                      prompt_version=prompt.prompt_version,
                      meta={"doctor_id": prompt.doctor_id, "nonce": prompt.nonce, "pass_no": pass_no, "mode": mode,
                            "manifest": {k: v for k, v in prompt.manifest.items() if k != "fact_ids"},
                            "manifest_facts": prompt.manifest_facts, "repair": repair,
                            "ruled_out": prompt.manifest.get("ruled_out", [])})


def allowed_cites(prompt: Prompt) -> set[str]:
    return set(prompt.manifest["facts"]) | {f"card:{c}" for c in prompt.manifest["cards"]}


def check_citations(draft: dict, prompt: Prompt) -> list[dict]:
    """Remove out-of-manifest citations in place; return what was removed."""
    ok = allowed_cites(prompt)
    removed = []

    def clean(lst, where):
        keep = []
        for c in lst or []:
            if c in ok:
                keep.append(c)
            else:
                removed.append({"where": where, "cite": c})
        return keep

    for h in draft.get("hypotheses", []):
        h["for"] = clean(h.get("for"), f"hypothesis {h.get('hid')} for")
        h["against"] = clean(h.get("against"), f"hypothesis {h.get('hid')} against")
    for a in draft.get("actions", []):
        a["cites"] = clean(a.get("cites"), f"action {a.get('aid')}")
    for sec, items in (draft.get("wellness") or {}).items():
        for i, it in enumerate(items or []):
            it["cites"] = clean(it.get("cites"), f"wellness {sec}[{i}]")
    return removed


def _truncate_why(draft: dict, max_words: int) -> None:
    for coll in ("hypotheses", "actions"):
        for it in draft.get(coll, []):
            w = (it.get("why") or "").split()
            if len(w) > max_words:
                it["why"] = " ".join(w[:max_words])


def run_one(seat: int, persona, view, gw, cfg, pass_no: int = 0, reserved: bool = False) -> DraftResult:
    prompt = build_doctor_prompt(persona, view)
    schema = persona_schema(cfg.draft_schema, persona.caps)
    mode = view.extras.get("mode", "clinical")
    res = DraftResult(persona.doctor_id, seat, prompt)
    out = gw.call(_request(prompt, persona.model_tier, schema, pass_no, mode), required_step=f"doctor:{persona.doctor_id}",
                  reserved=reserved)
    if out is None:
        res.status, res.reasons = "abstained", ["budget exhausted"]
        return res
    data, errs = out.data, _errors(out.data, schema)
    if errs:
        raw = out.raw if out.raw is not None else json.dumps(out.data)
        repair = ("Your previous output did not validate.\nYour output:\n" + (raw or "")[:4000] +
                  "\nValidation errors:\n" + "\n".join(errs) + "\nReturn corrected JSON only.")
        out2 = gw.call(_request(prompt, persona.model_tier, schema, pass_no, mode, repair, repair=True),
                       required_step=f"repair:{persona.doctor_id}")
        res.repaired = True
        if out2 is None:
            res.status, res.reasons = "abstained", ["invalid output; repair skipped (budget)"] + errs
            return res
        data, errs = out2.data, _errors(out2.data, schema)
        if errs:
            res.status, res.reasons = "abstained", ["invalid output after one repair"] + errs
            return res
    if data.get("draft_nonce") != prompt.nonce:
        res.status, res.reasons = "abstained", ["nonce mismatch: draft_nonce does not echo this prompt's nonce"]
        return res
    data["doctor_id"] = persona.doctor_id
    _truncate_why(data, persona.caps["max_why_words"])
    res.cite_violations = check_citations(data, prompt)
    if len(res.cite_violations) > 2:
        res.status = "low_trust"
        res.reasons.append(f"{len(res.cite_violations)} out-of-manifest citations removed")
    res.draft = data
    return res


def run_doctors(seated: dict[int, object], view, gw, cfg, pass_no: int = 0) -> list[DraftResult]:
    """Seats are called concurrently. Seats the budget cannot cover abstain (the run is then degraded)."""
    order = sorted(seated.items())
    affordable = 0
    while affordable < len(order) and gw.reserve(affordable + 1):
        affordable += 1
    results: dict[int, DraftResult] = {}
    with ThreadPoolExecutor(max_workers=max(1, affordable)) as pool:
        futs = {seat: pool.submit(run_one, seat, persona, view, gw, cfg, pass_no, True)
                for seat, persona in order[:affordable]}
        for seat, fut in futs.items():
            results[seat] = fut.result()
    for seat, persona in order[affordable:]:
        gw.budget.skip(f"doctor:{persona.doctor_id}", "budget exhausted; seat abstained")
        results[seat] = DraftResult(persona.doctor_id, seat, build_doctor_prompt(persona, view), status="abstained",
                                    reasons=["budget exhausted"])
    return [results[s] for s, _ in order]
