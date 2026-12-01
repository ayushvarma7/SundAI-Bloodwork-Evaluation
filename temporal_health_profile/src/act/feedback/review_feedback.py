"""Review-side feedback that is not a Part 1 fact (designdoc2 FB6, FB7, FB9). Deterministic, no LLM.

From one ReviewDecision and the plan it reviewed:
* FB6  `field_requests` -> NeedTracker votes with requested_by="clinician" (activated at once on the next
       `activate_due`, no vote threshold).
* FB7  `added_actions` whose target has no alias, or whose action type is unknown -> vocabulary proposals.
* FB9  accepted (or edited) **panel-only** entries (label "panel": no rule item) -> CandidateTracker rows, keyed by
       the entry's family:target key, with the concepts of the Part 1 facts their citations resolve to.

The Part 1 side of the same review (FB2-FB4) goes through writeback.submit_review.
"""
from __future__ import annotations

from typing import Any

ACCEPTED = ("accept", "edit")


def _concepts(cites: list[str], snapshot: dict) -> list[str]:
    alias = snapshot.get("fact_alias") or {}
    facts = [v.get("fact", v) for v in (snapshot.get("slice") or {}).get("facts", [])] + list(snapshot.get("facts") or [])
    by_id = {f["fact_id"]: f.get("concept_id") for f in facts if isinstance(f, dict) and f.get("fact_id")}
    out = []
    for c in cites or []:
        if not isinstance(c, str) or c.startswith("card:"):
            continue
        cid = by_id.get(alias.get(c, c))
        if cid and cid not in out:
            out.append(cid)
    return out


def record_review(decision, plan: dict, snapshot: dict, *, cfg=None, needs=None, vocab=None,
                  candidates=None) -> dict[str, Any]:
    """Apply FB6/FB7/FB9 for one review. Each sink is optional. Returns what was recorded."""
    pid = snapshot["person_id"]
    reviewer = f"clinician:{decision.reviewer_id}"
    out: dict[str, Any] = {"field_requests": [], "vocab_proposals": [], "candidates": []}

    if needs is not None and decision.field_requests:
        reqs = [{"field": r["field"], "kind": r.get("kind", "reported"),
                 "description": r.get("description") or r["field"], "why": r.get("why") or "requested by clinician"}
                for r in decision.field_requests if r.get("field")]
        needs.record(decision.run_id, pid, reqs, requested_by="clinician")
        out["field_requests"] = [r["field"] for r in reqs]

    if vocab is not None and cfg is not None and decision.added_actions:
        out["vocab_proposals"] = vocab.propose_unknown_targets(decision.added_actions, cfg, reviewer)

    if candidates is not None:
        entries = {e["entry_id"]: e for e in plan.get("entries", [])}
        for d in decision.items:
            e = entries.get(d.entry_id)
            if d.decision not in ACCEPTED or not e or e.get("rule_items") or not e.get("panel_items"):
                continue
            it = e["panel_items"][0]
            key = it.get("key") or f"{it.get('action_type')}:{it.get('target')}"
            candidates.record_accepted(decision.run_id, pid, key, it.get("action_type"), it.get("target"),
                                       _concepts(it.get("cites") or [], snapshot), it.get("person_text"),
                                       it.get("priority"), it.get("retest_days"))
            out["candidates"].append(key)
    return out
