"""Lens blocks: information allocation per doctor (designdoc2 section 5.6).

The registry is a dict: add a block by registering a function here and naming it in a persona's `lens`. Each
block declares max_lines. Every rendered line traces back to fact aliases or card ids in the snapshot view.
No block may render fired rules, variables, another doctor's output, or race or ethnicity: blocks only receive a
SnapshotLLMView, which has none of those.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import timedelta
from typing import Callable

from accum.models import utc
from act.context.matcher import hpo_codes
from act.llm_track.casecard import Line, cname, d, evidence, fact_line, render_core, value_text

CARD_DOMAINS = {"environment", "outbreak", "genetics", "biovariation", "screening", "population"}
EXPOSURE_CONCEPTS = {"c.residence", "c.travel", "c.occupation"}
LIFESTYLE_CONCEPTS = {"c.goal", "c.exercise", "c.diet_pattern", "c.sleep", "c.tobacco_smoking"}


def _newest(fs: list[dict]) -> list[dict]:
    return sorted(fs, key=lambda f: (utc(f["valid_from"]) if f.get("valid_from") else utc(f["recorded_at"]),
                                     f["fact_id"]), reverse=True)


def _indent(lines: list[Line]) -> list[Line]:
    for ln in lines:
        ln.text = "  " + ln.text
    return lines


def b_all_facts(view, persona=None) -> list[Line]:
    return _indent([fact_line(view, f) for f in _newest(evidence(view))])


def b_lab_trends(view, persona=None, k: int = 5) -> list[Line]:
    by: dict[str, list[dict]] = defaultdict(list)
    for f in evidence(view):
        if f.get("kind") == "measurement" and isinstance(f.get("value"), (int, float)):
            by[f["concept_id"]].append(f)
    out = []
    for cid in sorted(by):
        fs = sorted(by[cid], key=lambda f: utc(f["valid_from"]) if f.get("valid_from") else utc(f["recorded_at"]))[-k:]
        aliases = [view.alias_of()[f["fact_id"]] for f in fs]
        series = ", ".join(f"{a} {value_text(f)} ({d(f.get('valid_from'))})" for a, f in zip(aliases, fs))
        out.append(Line(f"  {cname(view, cid)}: {series}", facts=aliases))
    return out


def b_baseline_flags(view, persona=None) -> list[Line]:
    out = []
    for cid, b in sorted((view.extras.get("baseline") or {}).items()):
        refs = [view.alias_of()[x] for x in b.get("fact_ids", []) if x in view.alias_of()]
        status = {"beyond_own_variation": "beyond own variation", "within_noise": "within noise",
                  "insufficient_history": "insufficient history"}[b["status"]]
        detail = ""
        if b.get("change_pct") is not None:
            detail = f" ({b.get('basis', 'pairwise')}, {b['change_pct']:+.0f}% vs RCV {b['rcv_pct']:.0f}%)"
        out.append(Line(f"  {cname(view, cid)}: {status}{detail} [{', '.join(refs)}]", facts=refs))
    return out


def b_medications(view, persona=None) -> list[Line]:
    return _indent([fact_line(view, f) for f in _newest([f for f in evidence(view) if f["concept_id"] == "c.medication"])])


def b_findings_phenotype(view, persona=None) -> list[Line]:
    out = []
    for f in _newest(evidence(view)):
        codes = hpo_codes(f, view.concepts)
        if codes and f.get("subject", "patient") == "patient":
            ln = fact_line(view, f, extra=f"HPO {', '.join(codes)}")
            out.append(ln)
    return _indent(out)


def b_family_history(view, persona=None) -> list[Line]:
    return _indent([fact_line(view, f) for f in _newest([f for f in evidence(view) if f.get("subject") == "family_member"])])


def b_rare_matcher(view, persona=None) -> list[Line]:
    out = []
    for r in (view.extras.get("rare") or [])[:5]:
        refs = [view.alias_of()[x] for x in r.get("fact_ids", []) if x in view.alias_of()]
        out.append(Line(f"  {r['disease_id']} {r['name']}: overlap score {r['score']:.2f}; shared HPO "
                        f"{', '.join(r['shared'])} [{', '.join(refs)}]", facts=refs))
    return out or [Line("  no rare-disease candidates above zero overlap")]


def b_exposures(view, persona=None) -> list[Line]:
    fs = [f for f in evidence(view) if f["concept_id"] in EXPOSURE_CONCEPTS or "tick" in f["concept_id"]
          or "exposure" in f["concept_id"]]
    return _indent([fact_line(view, f) for f in _newest(fs)])


def b_goals_lifestyle(view, persona=None) -> list[Line]:
    return _indent([fact_line(view, f) for f in _newest([f for f in evidence(view) if f["concept_id"] in LIFESTYLE_CONCEPTS])])


def b_wearables(view, persona=None) -> list[Line]:
    doc_types = view.extras.get("doc_types") or {}
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for f in evidence(view):
        if doc_types.get(f["provenance"]["doc_id"]) != "device_export" or not f.get("valid_from"):
            continue
        dt = utc(f["valid_from"])
        week = (dt - timedelta(days=dt.weekday())).date().isoformat()
        groups[(f["concept_id"], week)].append(f)
    out = []
    for (cid, week), fs in sorted(groups.items()):
        nums = [float(f["value"]) for f in fs if isinstance(f.get("value"), (int, float)) and not isinstance(f.get("value"), bool)]
        refs = [view.alias_of()[f["fact_id"]] for f in fs]
        if nums:
            unit = fs[0].get("unit") or ""
            out.append(Line(f"  week of {week}: {cname(view, cid)} median {statistics.median(nums):g} {unit} "
                            f"(n={len(nums)}) [{', '.join(refs)}]", facts=refs))
        else:
            out += _indent([fact_line(view, f) for f in fs])
    return out


def b_prior_tests(view, persona=None) -> list[Line]:
    cutoff = view.valid_at - timedelta(days=730)
    fs = [f for f in evidence(view) if f.get("valid_from") and utc(f["valid_from"]) >= cutoff
          and (f.get("kind") == "measurement" or f["concept_id"] in ("c.referral", "c.procedure"))]
    by: dict[str, list[dict]] = defaultdict(list)
    for f in fs:
        by[f["concept_id"]].append(f)
    out = []
    for cid in sorted(by):
        items = sorted(by[cid], key=lambda f: utc(f["valid_from"]))
        refs = [view.alias_of()[f["fact_id"]] for f in items]
        if cid in ("c.referral", "c.procedure"):
            out += _indent([fact_line(view, f) for f in items])
        else:
            out.append(Line(f"  {cname(view, cid)} done on {', '.join(d(f['valid_from']) for f in items)} "
                            f"[{', '.join(refs)}]", facts=refs))
    return out


def b_gaps(view, persona=None) -> list[Line]:
    return [Line(f"  {cname(view, g['concept_id'])}: unknown (backfill {g.get('backfill_status', 'n/a')})")
            for g in view.gaps if g.get("status") == "unknown"]


def cards_block(domain: str) -> Callable:
    def render(view, persona=None) -> list[Line]:
        tag = persona.doctor_id if persona is not None else "quick_pass"
        out = []
        for key in view.cards:
            c = view.card_payloads.get(key)
            if not c or c["domain"] != domain or c["type"] != "soft" or tag not in c.get("lenses", []):
                continue
            out.append(Line(f"  card:{c['card_id']} ({c['source']}): {c['text']} Effect: {c['effect']}.",
                            cards=[c["card_id"]]))
        return out
    return render


# name -> (function, max_lines, heading)
BLOCKS: dict[str, tuple[Callable, int, str]] = {
    "core": (render_core, 40, ""),
    "all_facts": (b_all_facts, 60, "ALL FACTS (newest first)"),
    "lab_trends": (b_lab_trends, 20, "LAB TRENDS (last values)"),
    "baseline_flags": (b_baseline_flags, 20, "PERSONAL BASELINE (reference change value)"),
    "medications": (b_medications, 15, "MEDICATIONS"),
    "findings_phenotype": (b_findings_phenotype, 25, "FINDINGS (with HPO codes)"),
    "family_history": (b_family_history, 15, "FAMILY HISTORY"),
    "rare_matcher": (b_rare_matcher, 6, "RARE-DISEASE MATCHER (phenotype overlap, not a diagnosis)"),
    "exposures": (b_exposures, 15, "EXPOSURES (residence, travel, occupation)"),
    "goals_lifestyle": (b_goals_lifestyle, 15, "GOALS AND LIFESTYLE"),
    "wearables": (b_wearables, 15, "WEARABLES (weekly medians)"),
    "prior_tests": (b_prior_tests, 20, "TESTS IN THE LAST 24 MONTHS"),
    "gaps": (b_gaps, 10, "UNKNOWN FIELDS"),
}
BLOCK_NAMES = set(BLOCKS)


def is_block(name: str) -> bool:
    if name in BLOCKS:
        return True
    return name.startswith("cards:") and name.split(":", 1)[1] in CARD_DOMAINS


def render_block(name: str, view, persona=None) -> tuple[str, list[Line]]:
    """Returns (rendered text, lines). Empty blocks render a 'none' line so the doctor knows it looked."""
    if name.startswith("cards:"):
        domain = name.split(":", 1)[1]
        fn, cap, heading = cards_block(domain), 5, f"CONTEXT CARDS: {domain}"
    else:
        fn, cap, heading = BLOCKS[name]
    lines = fn(view, persona)[:cap]
    if name == "core":
        return "\n".join(ln.text for ln in lines), lines
    body = lines or [Line("  none")]
    return heading + "\n" + "\n".join(ln.text for ln in body), lines
