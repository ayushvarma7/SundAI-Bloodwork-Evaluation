"""Panel adjudicator (designdoc2 P2-8): one LLM call, disputed items only.

Input: the case card core; the disputed digest items, each showing its variants V1, V2, ... in seeded random order
with the cited facts' contents and no doctor names or nonces; the can't-miss protection rule; and the list of all
final item keys (for person_text). Output: a decision per disputed key, person_text for every final item, and a
test-likelihood table. The output never reaches any doctor. Code enforces can't-miss protection: a hypothesis a
doctor marked can't-miss with cited support survives at least as `consider`.
"""
from __future__ import annotations

import random

from act import prompt_files
from act.llm.client import LLMRequest
from act.llm_track.blocks import render_block
from act.llm_track.casecard import fact_line
from act.llm_track.digest import BUCKET_ORDER, majority_variant, merged_hypothesis, merged_item, variant_of
from act.llm_track.person_text import template

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["decisions", "person_text", "test_likelihoods"],
    "properties": {
        "decisions": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                 "required": ["key", "choose", "reason", "cites"],
                                                 "properties": {"key": {"type": "string"}, "choose": {"type": "string"},
                                                                "reason": {"type": "string"},
                                                                "cites": {"type": "array", "items": {"type": "string"}}}}},
        "person_text": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                   "required": ["key", "text"],
                                                   "properties": {"key": {"type": "string"}, "text": {"type": "string"}}}},
        "test_likelihoods": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["test_key", "given"],
            "properties": {"test_key": {"type": "string"}, "given": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["hid", "label"],
                "properties": {"hid": {"type": "string"},
                               "label": {"type": "string", "enum": ["positive_likely", "uncertain", "negative_likely"]}}}}}}},
    },
}


def _fact_contents(view, cites: list[str]) -> list[str]:
    idx = {f["fact_id"]: f for f in view.facts}
    out = []
    for c in cites:
        if c.startswith("card:"):
            card = next((p for p in view.card_payloads.values() if p["card_id"] == c[5:]), None)
            if card:
                out.append(f"    {c}: {card['text']}")
        elif c in view.fact_alias and view.fact_alias[c] in idx:
            out.append("    " + fact_line(view, idx[view.fact_alias[c]]).text)
    return out


def disputed_payload(view, disputed, seed: int) -> tuple[list[dict], dict[str, dict[str, dict]]]:
    """Variants labelled V1.. in seeded random order. Returns (payload for the prompt/meta, label map)."""
    rng = random.Random(seed)
    payload, labels = [], {}
    for it in disputed:
        vs = list(it.variants)
        rng.shuffle(vs)
        lab = {}
        variants = []
        for i, v in enumerate(vs, start=1):
            label = f"V{i}"
            lab[label] = v
            props = [x for x in it.items if (variant_of(x) if it.kind == "action" else {"bucket": x.get("bucket")}) == v]
            cites = sorted({c for x in props for c in (x.get("cites") or x.get("for") or [])})
            variants.append({"label": label, **v, "proposed_by": len({x["_doctor"] for x in props}),
                             "why": props[0].get("why", "") if props else "", "cites": cites,
                             "cited_facts": _fact_contents(view, cites)})
        labels[it.key] = lab
        payload.append({"key": it.key, "kind": it.kind, "support": it.support, "of": it.of,
                        "cant_miss": it.cant_miss, "variants": variants,
                        **({"name": it.items[0].get("name")} if it.kind == "hypothesis" else {})})
    return payload, labels


def _render_disputes(payload: list[dict]) -> str:
    out = ["DISPUTED ITEMS"]
    for p in payload:
        title = p["key"] + (f" ({p['name']})" if p.get("name") else "")
        out.append(f"- {title}: proposed by {p['support']} of {p['of']} panel members"
                   + ("; marked can't-miss" if p["cant_miss"] else ""))
        for v in p["variants"]:
            desc = ", ".join(f"{k}={v[k]}" for k in ("action_type", "priority", "retest_days", "bucket") if k in v)
            out.append(f"  {v['label']}: {desc}; why: {v['why']}")
            out += v["cited_facts"]
    return "\n".join(out)


def adjudicate(view, digest, gw, cfg, *, mode: str, seed: int, pass_no: int = 0) -> dict:
    """Returns {"items", "hypotheses", "person_text", "test_likelihoods", "notes", "calls"}."""
    disputed = [it for it in digest if it.disputed]
    agreed = [it for it in digest if not it.disputed]
    payload, labels = disputed_payload(view, disputed, seed)
    final_keys = [it.key for it in digest if it.kind == "action"]
    tmode = cfg.loop.get("person_text_mode", "llm") if hasattr(cfg, "loop") else "llm"
    decisions: dict[str, dict] = {}
    person: dict[str, str] = {}
    likelihoods: list[dict] = []
    notes: list[dict] = []
    data = None
    hyps_for_table = [{"hid": it.key, "name": it.items[0].get("name")} for it in digest if it.kind == "hypothesis"]
    if disputed or tmode != "template":
        version, system = prompt_files.load("panel_adjudicator")
        core, _ = render_block("core", view)
        blocks = [core, _render_disputes(payload) if disputed else "DISPUTED ITEMS\nnone",
                  "FINAL ITEM KEYS (write person_text for each): " + ", ".join(final_keys) +
                  "\nHYPOTHESES (for test_likelihoods): " + "; ".join(f"{h['hid']} {h['name']}" for h in hyps_for_table)]
        role = "panel_adjudicator" if disputed else "person_text"
        tier = "adjudicator" if disputed else "cheap"
        req = LLMRequest(role=role, tier=tier, system=system, blocks=blocks, schema=SCHEMA, prompt_version=version,
                         meta={"pass_no": pass_no, "disputed": payload, "final_keys": final_keys,
                               "hypotheses": hyps_for_table, "mode": mode})
        res = gw.call(req, required_step=role)
        data = res.data if res is not None else None
        if res is None:
            notes.append({"key": None, "how": "budget exhausted: majority variant and template text used"})
    if data:
        for d in data.get("decisions", []):
            decisions[d["key"]] = d
        for p in data.get("person_text", []):
            person[p["key"]] = p["text"]
        likelihoods = data.get("test_likelihoods", [])
    items, hyps = [], []
    for it in agreed + disputed:
        if it.disputed:
            d = decisions.get(it.key)
            choice = (d or {}).get("choose")
            if d is None:
                v = majority_variant(it, mode, cfg)
                notes.append({"key": it.key, "how": "no decision; majority variant kept", "variant": v})
            elif choice == "drop":
                if it.kind == "hypothesis" and it.cant_miss and any(x.get("for") for x in it.items):
                    v = {"bucket": "consider"}
                    notes.append({"key": it.key, "how": "drop refused: can't-miss with cited support kept as consider",
                                  "reason": d.get("reason")})
                else:
                    notes.append({"key": it.key, "how": "dropped", "reason": d.get("reason"), "cites": d.get("cites", [])})
                    continue
            else:
                v = labels.get(it.key, {}).get(choice)
                if v is None:
                    v = majority_variant(it, mode, cfg)
                    notes.append({"key": it.key, "how": f"unknown label {choice}; majority variant kept"})
                else:
                    notes.append({"key": it.key, "how": f"chose {choice}", "variant": v, "reason": d.get("reason"),
                                  "cites": d.get("cites", [])})
            if it.kind == "hypothesis" and it.cant_miss and any(x.get("for") for x in it.items):
                if v.get("bucket") not in BUCKET_ORDER:
                    v = {"bucket": "consider"}
        else:
            v = it.variants[0]
        if it.kind == "action":
            m = merged_item(it, v, cfg)
            m["person_text"] = person.get(it.key) or template(m)
            m["person_text_source"] = "llm" if it.key in person else "template"
            items.append(m)
        else:
            hyps.append(merged_hypothesis(it, v["bucket"]))
    return {"items": items, "hypotheses": hyps, "test_likelihoods": likelihoods, "notes": notes,
            "adjudicator_input": payload}
