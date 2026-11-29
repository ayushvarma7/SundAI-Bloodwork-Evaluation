"""Write-back to Part 1 (designdoc2 FB1-FB5).

FB1  final plan -> Part 1 plan / hypothesis / question facts via write_inferred (inferred, never evidence).
FB2  review decisions -> a `clinician_review` raw document, mapped deterministically (no LLM) by Part 1 into
     clinician_assessment facts (human, evidence-eligible).
FB3  hypothesis confirm / rule out -> c.condition present / absent (rule-outs show in future case cards).
FB4  fact corrections -> Part 1 supersede (system-time close) and, for a wrong value, a corrected fact.
FB5  added findings -> a `clinician_note` raw document through normal Part 1 extraction.
"""
from __future__ import annotations

import json
from typing import Any

from accum.llm_cache import CacheMiss, LLMRefused, LLMUnavailable
from accum.models import utc


def _alias_map(snapshot: dict) -> dict[str, str]:
    return dict(snapshot.get("fact_alias") or {})


def _resolve(cites: list[str], alias: dict[str, str]) -> list[str]:
    out = []
    for c in cites or []:
        if not isinstance(c, str) or c.startswith("card:"):
            continue
        fid = alias.get(c, c)
        if fid not in out:
            out.append(fid)
    return out


def _entry_summary(entry: dict) -> dict:
    panel = entry.get("panel_items") or []
    rules = entry.get("rule_items") or []
    if panel:
        p = panel[0]
        at, tgt, pri, rd = p.get("action_type"), p.get("target"), p.get("priority"), p.get("retest_days")
        text = p.get("person_text") or p.get("why") or ""
    elif rules:
        r = rules[0]["rule"]
        at, tgt, pri, rd = (r["action_types"] or [None])[0], next((t for t in r["tests"] if t != "*"), None), \
            r["priority"], r["retest_days"]
        text = r["action_text_doctor"]
    else:
        at = tgt = pri = rd = None
        text = ""
    return {"label": entry.get("label"), "action_type": at, "target": tgt, "priority": pri, "retest_days": rd,
            "rule_ids": [ri["rule"]["rule_id"] for ri in rules], "text": text}


def _entry_cites(entry: dict, alias: dict[str, str]) -> list[str]:
    cites: list[str] = []
    for p in entry.get("panel_items") or []:
        cites += _resolve(p.get("cites", []), alias)
    for ri in entry.get("rule_items") or []:
        for v in (ri.get("inputs") or {}).values():
            cites += [f for f in (v or {}).get("fact_ids", []) if f]
    seen, out = set(), []
    for c in cites:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def write_back_detailed(api, ctx, plan: dict, snapshot: dict, run_id: str) -> tuple[list[str], list[dict]]:
    pid = snapshot["person_id"]
    alias = _alias_map(snapshot)
    written, skipped = [], []

    def attempt(kind: str, payload: dict, cites: list[str], ref: str) -> None:
        if not cites:
            skipped.append({"ref": ref, "reason": "no resolvable evidence citation"})
            return
        try:
            written.append(api.write_inferred(pid, kind, payload, cites, run_id))
        except ValueError as ex:
            skipped.append({"ref": ref, "reason": str(ex)})

    for e in plan.get("entries", []):
        s = _entry_summary(e)
        kind = "question" if s["action_type"] == "ask_patient" else "plan"
        payload = {"text": s["text"], "entry_id": e["entry_id"], "label": s["label"], "action_type": s["action_type"],
                   "target": s["target"], "priority": s["priority"], "retest_days": s["retest_days"],
                   "rule_ids": s["rule_ids"]}
        attempt(kind, payload, _entry_cites(e, alias), e["entry_id"])
    for h in plan.get("hypotheses", []):
        ref = h.get("hid") or h.get("key") or h.get("name")
        payload = {"text": h.get("name", ""), "hid": h.get("hid"), "key": h.get("key"), "bucket": h.get("bucket"),
                   "codes": h.get("codes")}
        attempt("hypothesis", payload, _resolve(h.get("for") or h.get("cites") or [], alias), str(ref))
    return written, skipped


def write_back(api, ctx, plan: dict, snapshot: dict, run_id: str) -> list[str]:
    """FB1. Returns the Part 1 fact ids written. Entries without a resolvable evidence citation are skipped
    (see write_back_detailed for the report)."""
    return write_back_detailed(api, ctx, plan, snapshot, run_id)[0]


def review_document(decision, plan: dict, snapshot: dict) -> str:
    alias = _alias_map(snapshot)
    entries = {e["entry_id"]: e for e in plan.get("entries", [])}
    hyps = {}
    for h in plan.get("hypotheses", []):
        for k in (h.get("hid"), h.get("key")):
            if k:
                hyps[k] = h
    items = []
    for d in decision.items:
        e = entries.get(d.entry_id, {})
        items.append({"entry_id": d.entry_id, "decision": d.decision, "edits": d.edits, "reason": d.reason,
                      "summary": _entry_summary(e) if e else {}})
    hypotheses = []
    for h in decision.hypotheses:
        src = hyps.get(h.hid, {})
        hypotheses.append({"hid": h.hid, "name": src.get("name") or h.hid, "codes": src.get("codes"),
                           "decision": h.decision, "reason": h.reason, "reopen_after_days": h.reopen_after_days})
    corrections = []
    for c in decision.fact_corrections:
        c = dict(c)
        c["fact_id"] = alias.get(c["fact_id"], c["fact_id"])
        corrections.append(c)
    doc = {"run_id": decision.run_id, "reviewer_id": decision.reviewer_id,
           "decided_at": utc(decision.decided_at).isoformat(), "items": items, "hypotheses": hypotheses,
           "fact_corrections": corrections, "added_facts": list(decision.added_facts),
           "release_to_person": decision.release_to_person}
    return json.dumps(doc, indent=1, sort_keys=True, default=str)


def submit_review(api, ctx, decision, plan: dict, snapshot: dict):
    """FB2-FB4: store the review as a raw document and ingest it through Part 1's deterministic mapper."""
    content = review_document(decision, plan, snapshot)
    at = utc(decision.decided_at)
    doc, created = ctx.rawstore.put(content, patient_id=snapshot["person_id"], doc_type="clinician_review",
                                    authored_at=at, authored_precision="exact", source="clinician_review",
                                    synthetic=True, licence="synthetic", received_at=at)
    res = api.ingest_document(doc)
    if not created:
        res.duplicate = True
    return res


def submit_added_findings(api, decision, person_id: str) -> dict[str, Any] | None:
    """FB5: clinician-entered findings -> a clinician_note document through normal Part 1 extraction. If the LLM is
    unavailable the document is stored and extraction stays pending (no crash)."""
    if not decision.added_facts:
        return None
    lines = [f"Clinician-entered findings (review of run {decision.run_id}, reviewer {decision.reviewer_id}):"]
    for f in decision.added_facts:
        if f.get("text"):
            lines.append(f"- {f['text']}")
        else:
            val = f.get("value", "")
            unit = f" {f['unit']}" if f.get("unit") else ""
            when = f" on {f['date']}" if f.get("date") else ""
            lines.append(f"- {f.get('concept', 'finding')}: {val}{unit}{when}")
    at = utc(decision.decided_at)
    doc, _ = api.ctx.rawstore.put("\n".join(lines) + "\n", patient_id=person_id, doc_type="clinician_note",
                                  authored_at=at, authored_precision="day", source="clinician_review",
                                  synthetic=True, licence="synthetic", received_at=at)
    try:
        res = api.ingest_document(doc)
        return {"doc_id": doc.doc_id, "pending": False, "result": res}
    except (CacheMiss, LLMUnavailable, LLMRefused) as ex:
        return {"doc_id": doc.doc_id, "pending": True, "note": f"extraction pending: {type(ex).__name__}: {ex}"}
