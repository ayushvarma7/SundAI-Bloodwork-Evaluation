"""Re-ask with a FIXED template (designdoc2 P2-12, section 9.2). This is how doctor isolation is preserved.

build_reask_prompt(doctor_id, own_prompt, own_item, opposing) is the only way to make a re-ask prompt. It is built
from that doctor's own original prompt (same cached prefix), that doctor's own draft item, and the opposing
position's structured fields only (action type, target, priority, timing, and for a guideline position its
action_text_doctor + source + section, plus the contents of the facts it cites). No adjudicator prose, no other
doctor's text, no digest. A change without a new citation is rejected by code (deference_without_evidence).
"""
from __future__ import annotations

import json

from act import prompt_files
from act.llm.client import LLMRequest

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["decision", "cites", "why"],
          "properties": {"decision": {"type": "string", "enum": ["keep", "change", "drop"]},
                         "cites": {"type": "array", "items": {"type": "string"}}, "why": {"type": "string"}}}
OWN_FIELDS = ("aid", "action_type", "target", "target_detail", "priority", "retest_days", "why", "cites")
OPPOSING_FIELDS = ("action_types", "targets", "priority", "retest_days", "action_text_doctor", "source", "section",
                   "cited_facts")


def build_reask_prompt(doctor_id: str, own_prompt, own_item: dict, opposing: dict):
    version, tmpl = prompt_files.load("reask_template")
    own = {k: own_item.get(k) for k in OWN_FIELDS if k in own_item}
    opp = {k: opposing[k] for k in OPPOSING_FIELDS if k in opposing}
    # plain placeholder substitution: the template contains literal JSON braces, so str.format cannot be used
    block = (tmpl.replace("{own_item}", json.dumps(own, indent=1)).replace("{opposing}", json.dumps(opp, indent=1))
             .replace("{nonce}", own_prompt.nonce))
    return LLMRequest(role="reask", tier="doctor", system=own_prompt.system, blocks=list(own_prompt.blocks) + [block],
                      schema=SCHEMA, prompt_version=f"{own_prompt.prompt_version}+{version}",
                      meta={"doctor_id": doctor_id, "nonce": own_prompt.nonce,
                            "own_cites": list(own_item.get("cites") or []),
                            "new_cites": [c for c in opposing.get("cite_ids", []) if c not in (own_item.get("cites") or [])],
                            "manifest_facts": own_prompt.manifest_facts})


def judge(answer: dict | None, own_item: dict, allowed: set[str]) -> tuple[str, str | None]:
    """-> (effective decision, violation). A change or drop needs a citation that is new relative to the doctor's
    original item and allowed (its own manifest or the opposing position's cited facts)."""
    if not answer or answer.get("decision") not in ("keep", "change", "drop"):
        return "keep", "invalid_answer"
    d = answer["decision"]
    if d == "keep":
        return "keep", None
    new = [c for c in answer.get("cites", []) if c not in (own_item.get("cites") or []) and c in allowed]
    if not new:
        return "keep", "deference_without_evidence"
    return d, None
