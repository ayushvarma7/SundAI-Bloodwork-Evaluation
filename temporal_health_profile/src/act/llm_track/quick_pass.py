"""Quick pass (designdoc2 P2-10): clean panels, one cheap call. Output goes through verify and patch; the critic
is skipped at quick depth unless critic_on_quick is true."""
from __future__ import annotations

from act import prompt_files
from act.config_loader import api_schema
from act.llm.client import LLMRequest
from act.llm_track.prompts import _manifest, render_lens

BLOCKS = ["core", "goals_lifestyle", "wearables", "baseline_flags", "cards:screening"]


def schema(cfg) -> dict:
    cites = {"type": "array", "items": {"type": "string"}}
    wl = {"type": "array", "maxItems": 3, "items": {"type": "object", "additionalProperties": False,
                                                    "required": ["text", "cites"],
                                                    "properties": {"text": {"type": "string"}, "cites": cites}}}
    return {"type": "object", "additionalProperties": False, "required": ["wellness", "actions"],
            "properties": {
                "wellness": {"type": "object", "additionalProperties": False, "required": ["going_well", "watching", "work_on"],
                             "properties": {"going_well": wl, "watching": wl, "work_on": wl}},
                "actions": {"type": "array", "maxItems": 3, "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["aid", "action_type", "target", "target_detail", "priority", "retest_days", "why",
                                 "cites", "supports", "person_text"],
                    "properties": {"aid": {"type": "string"},
                                   "action_type": {"type": "string", "enum": list(cfg.ACTION_TYPES)},
                                   "target": {"type": "string"}, "target_detail": {"type": ["string", "null"]},
                                   "priority": {"type": "string", "enum": list(cfg.PRIORITIES)},
                                   "retest_days": {"type": ["integer", "null"], "enum": [*cfg.RETEST_DAYS, None]},
                                   "why": {"type": "string"}, "cites": cites, "supports": cites,
                                   "person_text": {"type": "string"}}}}}}


def quick_pass(view, gw, cfg, *, pass_no: int = 0) -> tuple[dict | None, dict]:
    version, system = prompt_files.load("quick_pass")
    sc_v, shared = prompt_files.load("shared_contract")
    texts, lines_by = render_lens(view, None, BLOCKS)
    manifest, mf = _manifest(view, BLOCKS, lines_by)
    panel_aliases = [a for ln in lines_by.get("core", []) for a in ln.facts if ln.text.startswith("  f")]
    req = LLMRequest(role="quick_pass", tier="cheap", system=system, blocks=[texts[0], "\n\n".join(texts[1:])],
                     schema=api_schema(schema(cfg)), prompt_version=f"{version}",
                     meta={"pass_no": pass_no, "manifest": manifest, "manifest_facts": mf, "panel_aliases": panel_aliases,
                           "mode": view.extras.get("mode")})
    res = gw.call(req, required_step="quick_pass")
    return (res.data if res is not None else None), manifest


def to_plan(data: dict | None, cfg) -> dict:
    """Quick-pass output -> panel plan shape (support 1 of 1)."""
    items = []
    for a in (data or {}).get("actions", [])[:3]:
        key = f"{cfg.family(a['action_type'])}:{cfg.normalize_target(a.get('target'))}"
        items.append({"item_id": key, "key": key, "action_type": a["action_type"], "family": cfg.family(a["action_type"]),
                      "target": cfg.normalize_target(a.get("target")), "target_detail": a.get("target_detail"),
                      "priority": a.get("priority"), "retest_days": a.get("retest_days"), "why": a.get("why", ""),
                      "cites": list(a.get("cites") or []), "supports": [], "support": 1, "of": 1,
                      "supporters": [["quick_pass", a.get("aid", "a1")]], "person_text": a.get("person_text"),
                      "person_text_source": "llm"})
    return {"items": items, "hypotheses": [], "wellness": (data or {}).get("wellness")}
