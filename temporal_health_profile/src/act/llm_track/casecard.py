"""The `core` block: a compact, ID-tagged case card (designdoc2 P2-6). The only patient data every LLM sees.

Every line that states a fact carries its fact alias (f<n>). Age is shown as a 5-year band. Reference ranges are
the source's only. Race and ethnicity never appear (they are dropped before the view is built, and again here).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from accum.models import utc
from act.context.matcher import age_at

SENSITIVE_CONCEPTS = {"c.race_ethnicity"}
INFERRED = {"hypothesis", "plan", "question", "imputed"}


@dataclass
class Line:
    text: str
    facts: list[str] = field(default_factory=list)   # fact aliases
    cards: list[str] = field(default_factory=list)   # card ids


def d(v) -> str:
    return utc(v).date().isoformat() if v else "?"


def cname(view, cid: str) -> str:
    return (view.concepts.get(cid) or {}).get("name") or cid.removeprefix("c.")


def value_text(f: dict) -> str:
    v = f.get("value")
    if f.get("original_value") not in (None, "") and f.get("original_unit"):
        return f"{f['original_value']} {f['original_unit']}"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{round(float(v), 2):g} {f.get('unit') or ''}".strip()
    if isinstance(v, dict):
        parts = [f"{k}={x}" for k, x in v.items() if x not in (None, "", []) and k != "hpo"]
        return ", ".join(parts)
    return "" if v is None else str(v)


def fact_line(view, f: dict, *, with_date: bool = True, extra: str = "") -> Line:
    alias = view.alias_of().get(f["fact_id"], "f?")
    subj = f"{f.get('relation')}: " if f.get("subject") == "family_member" else ""
    neg = "NO " if f.get("assertion") == "absent" else ("possible " if f.get("assertion") == "possible" else "")
    vt = value_text(f)
    ref = f"  [ref {f['reference_range']}]" if f.get("reference_range") else ""
    when = f"  {d(f.get('valid_from'))}" if with_date and f.get("valid_from") else ""
    text = f"{alias} {subj}{neg}{cname(view, f['concept_id'])}" + (f" {vt}" if vt else "") + ref + when
    if extra:
        text += f"  {extra}"
    return Line(text, facts=[alias])


def evidence(view) -> list[dict]:
    return [f for f in view.facts if f.get("kind") not in INFERRED and f["concept_id"] not in SENSITIVE_CONCEPTS]


def age_band(view) -> str | None:
    a = age_at(evidence(view), view.valid_at)
    if a is None:
        return None
    lo = int(a // 5 * 5)
    return f"{lo}–{lo + 4}"


def latest_draw(view) -> tuple[str | None, list[dict]]:
    """The most recent measurement document (a lab draw) and its facts."""
    meas = [f for f in evidence(view) if f.get("kind") == "measurement" and f.get("valid_from")]
    if not meas:
        return None, []
    labs = [f for f in meas if (view.extras.get("doc_types") or {}).get(f["provenance"]["doc_id"]) != "device_export"]
    pool = labs or meas
    last = max(pool, key=lambda f: (utc(f["valid_from"]), f["provenance"]["doc_id"]))
    doc = last["provenance"]["doc_id"]
    return doc, sorted([f for f in pool if f["provenance"]["doc_id"] == doc], key=lambda f: f["concept_id"])


def ruled_out(view) -> list[dict]:
    return [f for f in evidence(view) if f["concept_id"] == "c.condition" and f.get("assertion") == "absent"
            and (f.get("attributes") or {}).get("ruled_out_by_clinician")]


def render_core(view, persona=None) -> list[Line]:
    ex = view.extras
    lines = [Line(f"CASE  {view.person_id}  as of {d(view.valid_at)}  mode: {ex.get('mode', '?')}  "
                  f"depth: {ex.get('depth', '?')}")]
    sex = next((f for f in evidence(view) if f["concept_id"] == "c.sex"), None)
    band = age_band(view)
    demo = ", ".join(x for x in [str(sex["value"])[:1].upper() if sex else None, band] if x) or "unknown"
    lines.append(Line(f"DEMO  {demo}", facts=[view.alias_of()[sex["fact_id"]]] if sex else []))
    doc, panel = latest_draw(view)
    if panel:
        draws = ex.get("draw_alias") or {}
        lines.append(Line(f"PANEL ({d(panel[0]['valid_from'])}, draw {draws.get(doc, 'd?')})"))
        flags = ex.get("baseline") or {}
        for f in panel[:14]:
            b = flags.get(f["concept_id"], {})
            note = {"beyond_own_variation": "beyond own variation " + b.get("direction", ""),
                    "within_noise": "within noise"}.get(b.get("status"), "")
            ln = fact_line(view, f, with_date=False, extra=note.strip())
            ln.text = "  " + ln.text
            lines.append(ln)
    else:
        lines.append(Line("PANEL none"))
    since = view.last_run_at
    sym_concepts = set(ex.get("symptom_concepts") or [])
    syms = [f for f in evidence(view) if f["concept_id"] in sym_concepts and f.get("assertion") == "present"
            and (since is None or utc(f["recorded_at"]) > utc(since))]
    label = "since last run" if since else "recorded"
    if syms:
        lines.append(Line(f"SYMPTOMS {label}:"))
        for f in syms[:6]:
            ln = fact_line(view, f)
            ln.text = "  " + ln.text
            lines.append(ln)
    else:
        lines.append(Line(f"SYMPTOMS {label}: none"))
    ro = ruled_out(view)
    if ro:
        parts, refs = [], []
        for f in ro[:5]:
            alias = view.alias_of().get(f["fact_id"], "f?")
            nm = f["value"].get("name") if isinstance(f.get("value"), dict) else str(f.get("value"))
            parts.append(f"{nm} ({alias}, {d(f.get('valid_from'))})")
            refs.append(alias)
        lines.append(Line("RULED OUT by clinician: " + "; ".join(parts), facts=refs))
    else:
        lines.append(Line("RULED OUT by clinician: none"))
    gaps = [g for g in view.gaps if g.get("status") == "unknown"]
    if gaps:
        lines.append(Line("GAPS  " + " · ".join(f"{cname(view, g['concept_id'])}: unknown" for g in gaps[:6])))
    if view.focus:
        lines.append(Line(f"QUESTION from clinician: {view.focus}"))
    return lines[:40]
