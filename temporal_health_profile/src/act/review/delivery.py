"""Delivery policy (designdoc2 P2-13, config/delivery.yaml): does this plan need clinician review before the
person sees it?

    require_review_if_any: [clinical_item, tracks_disagree, urgent]
    wellness_only_requires_review: true    # open decision; default safe

A clinical item is any rule item, any hypothesis, or any panel item whose action family is clinical (test, visit,
urgent, medication). A panel item whose family can't be determined counts as clinical (safe default). A plan with
only wellness sections and non-clinical items (lifestyle, monitor, no_action) is "wellness only".
"""
from __future__ import annotations

CLINICAL_FAMILIES = {"test", "visit", "urgent", "medication", "unknown"}


def _family(item: dict, cfg=None) -> str:
    fam = item.get("family")
    if fam:
        return fam
    if cfg is not None and item.get("action_type"):
        return cfg.family(item["action_type"])
    return "unknown"


def review_reasons(plan: dict, policy: dict, *, mode: str | None = None, cfg=None) -> list[str]:
    """Reasons that make review required (empty list: releasable without review)."""
    want = set(policy.get("require_review_if_any", ["clinical_item", "tracks_disagree", "urgent"]))
    out: list[str] = []
    entries = plan.get("entries", [])
    if "urgent" in want and (plan.get("urgent_alerts") or any(e.get("display_priority") == "urgent" for e in entries)):
        out.append("urgent")
    if "tracks_disagree" in want and any(e.get("label") == "tracks_disagree" for e in entries):
        out.append("tracks_disagree")
    if "clinical_item" in want:
        clinical = any(e.get("rule_items") for e in entries) or plan.get("hypotheses") or any(
            _family(p, cfg) in CLINICAL_FAMILIES for e in entries for p in e.get("panel_items", []))
        if clinical:
            out.append("clinical_item")
    if not out and policy.get("wellness_only_requires_review", True):
        out.append("wellness_only_requires_review")
    return out


def requires_review(plan: dict, policy: dict, *, mode: str | None = None, cfg=None) -> bool:
    return bool(review_reasons(plan, policy, mode=mode, cfg=cfg))


def can_release(plan: dict, policy: dict, reviews: list[dict] | None = None, *, cfg=None) -> bool:
    """Releasable to the person: no review required, or a submitted review released it."""
    if not requires_review(plan, policy, cfg=cfg):
        return True
    return any((r.get("body", r) or {}).get("release_to_person") for r in reviews or [])
