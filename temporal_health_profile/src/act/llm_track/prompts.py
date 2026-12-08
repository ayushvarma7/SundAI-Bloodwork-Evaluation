"""Doctor prompt builder (designdoc2 P2-6, section 9.2).

build_doctor_prompt(persona, view) is the ONLY way to make a first-pass doctor prompt. It accepts a persona and a
SnapshotLLMView and nothing else: no run store, no drafts, no digest, no rules. Layout (cache-friendly):

    system:  shared_contract.md                                  <- cache breakpoint
    user[0]: core block (case card), identical for every doctor   <- cache breakpoint
    user[1]: lens blocks for this doctor
    user[2]: persona stance + draft_nonce + focus question

The nonce is derived from the snapshot id and the doctor id (unique per doctor, never shown to anyone else, and
stable so the record/replay cache can replay a run; ADR P2-006).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from act import prompt_files
from act.llm_track.casecard import ruled_out
from act.llm_track.blocks import render_block

SENSITIVE_CONCEPTS = {"c.race_ethnicity"}
WELLNESS_TEXT = {
    "wellness": "Also fill `wellness` (going_well, watching, work_on; at most 3 items each, each citing IDs).",
    "mixed": "Also fill `wellness` (going_well, watching, work_on; at most 3 items each, each citing IDs).",
    "clinical": "Set `wellness` to null.",
}


@dataclass
class Prompt:
    system: str
    blocks: list[str]
    manifest: dict
    prompt_version: str
    nonce: str
    doctor_id: str
    manifest_facts: dict = field(default_factory=dict)  # alias -> {concept_id, valid_from} (test double only)


def nonce_for(snapshot_id: str, doctor_id: str, salt: str = "") -> str:
    h = hashlib.sha256(f"nonce|{snapshot_id}|{doctor_id}|{salt}".encode()).hexdigest()
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    return "".join(alphabet[int(h[i:i + 2], 16) % 36] for i in range(0, 24, 2))


def _manifest(view, block_names: list[str], lines_by_block: dict[str, list]) -> tuple[dict, dict]:
    facts: list[str] = []
    cards: list[str] = []
    for name in block_names:
        for ln in lines_by_block.get(name, []):
            for a in ln.facts:
                if a not in facts:
                    facts.append(a)
            for c in ln.cards:
                if c not in cards:
                    cards.append(c)
    by_alias = {a: view.fact_alias[a] for a in facts if a in view.fact_alias}
    fact_index = {f["fact_id"]: f for f in view.facts}
    mf = {a: {"concept_id": fact_index[fid]["concept_id"], "valid_from": fact_index[fid].get("valid_from")}
          for a, fid in by_alias.items() if fid in fact_index}
    return {"blocks": list(block_names), "facts": facts, "fact_ids": by_alias, "cards": cards}, mf


def render_lens(view, persona, names: list[str]) -> tuple[list[str], dict[str, list]]:
    texts, lines_by = [], {}
    for name in names:
        text, lines = render_block(name, view, persona)
        texts.append(text)
        lines_by[name] = lines
    return texts, lines_by


def build_doctor_prompt(persona, view) -> Prompt:
    if any(f["concept_id"] in SENSITIVE_CONCEPTS for f in view.facts):
        raise ValueError("sensitive concepts must be dropped before a prompt is built (Q9)")
    sc_v, shared = prompt_files.load("shared_contract")
    fr_v, frame = prompt_files.load("doctor_frame")
    core_text, core_lines = render_block("core", view, persona)
    lens = [b for b in persona.lens if b != "core"]
    texts, lines_by = render_lens(view, persona, lens)
    lines_by["core"] = core_lines
    nonce = nonce_for(view.snapshot_id, persona.doctor_id)
    mode = view.extras.get("mode", "clinical")
    caps = persona.caps
    frame_text = frame.format(
        stance=persona.stance.strip(), mode=mode, wellness_instruction=WELLNESS_TEXT.get(mode, ""),
        max_hypotheses=caps["max_hypotheses"], max_actions=caps["max_actions"], max_needs=caps["max_needs"],
        max_why_words=caps["max_why_words"],
        focus=f"Clinician's question: {view.focus}" if view.focus else "", nonce=nonce,
    ).replace("\n\n\n", "\n\n")
    manifest, mf = _manifest(view, ["core", *lens], lines_by)
    manifest.update({"nonce": nonce, "doctor_id": persona.doctor_id, "persona": persona.ref})
    # the clinician rule-outs this doctor's core block shows (already in the prompt text); recorded so the run
    # trail and the fake model's `reraise_ruled_out` behavior can refer to them
    alias = view.alias_of()
    manifest["ruled_out"] = [{"name": (f.get("value") or {}).get("name") if isinstance(f.get("value"), dict) else f.get("value"),
                              "fact": alias.get(f["fact_id"]),
                              "old_cites": [a for a in manifest["facts"] if a != alias.get(f["fact_id"])][:2]}
                             for f in ruled_out(view)]
    return Prompt(system=shared, blocks=[core_text, "\n\n".join(texts) or "(no extra blocks)", frame_text],
                  manifest=manifest, prompt_version=f"{sc_v}+{fr_v}+{persona.ref}", nonce=nonce,
                  doctor_id=persona.doctor_id, manifest_facts=mf)
