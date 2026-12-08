"""Retraction check (VibeCoded PR-010): which recommendations relied on a fact that was later retracted, and what did
the clinician decide about them?

A fact is *retracted* when its latest version is superseded with no successor version: "entered in error" (FB4), or a
wrong value that a clinician corrected (the old fact is superseded and a replacement carries `attributes.corrects`).
A state that was merely closed (a new version with an end date) is not retracted: it is still believed.

Every link of the chain is already recorded as ids, so this is a read-only scan; nothing is stored:
    retracted fact  <- cited by a final-plan entry or hypothesis (resolved exactly as write-back resolves them)
                    <- decided in the run's latest review (accept / edit / reject / defer, confirm / keep open / rule out)
    and the plan / question / hypothesis facts written back to Part 1 that cite it (provenance.cites).

Nothing here reaches a prompt: the LLM track never sees this module's output (Q1, Q2, Q9 unchanged).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime

from accum.models import FactKind
from act.feedback.writeback import _resolve

APPROVED, UNREVIEWED, DECLINED = "approved", "unreviewed", "declined"
LEVEL_ORDER = {APPROVED: 0, UNREVIEWED: 1, DECLINED: 2}
_APPROVING = {"accept", "edit", "confirm"}
_WRITTEN_BACK = (FactKind.PLAN, FactKind.QUESTION, FactKind.HYPOTHESIS)


@dataclass(frozen=True)
class Retraction:
    fact_id: str
    concept_id: str
    label: str                       # "Penicillin allergy"
    value: str                       # short value text, "" for a bare yes/no fact
    recorded_at: datetime
    retracted_at: datetime
    reason: str                      # "entered in error" or "corrected"
    replaced_by: str | None = None   # the correcting fact (wrong-value corrections only)
    replacement_value: str | None = None


@dataclass
class Finding:
    person_id: str
    run_id: str | None               # None: a written-back fact with no run in this store ("record only")
    item_kind: str                   # "entry" or "hypothesis"
    item_id: str                     # entry_id or hid
    item_text: str
    cited_via: list[str]             # "panel", "rule DM_RANGE_A1C", "hypothesis", "written-back fact"
    retraction: Retraction
    run_known_at: str | None = None  # what the run's record was "as known at"
    decision: str | None = None      # latest review decision for this item, None if not reviewed
    reviewer: str | None = None
    decided_at: str | None = None
    released_to_person: bool = False
    written_back: list[str] = field(default_factory=list)   # Part 1 fact ids of this item's write-back

    @property
    def level(self) -> str:
        if self.decision is None:
            return UNREVIEWED
        return APPROVED if self.decision in _APPROVING else DECLINED

    @property
    def sort_key(self) -> tuple:
        return (LEVEL_ORDER[self.level], not self.released_to_person, self.person_id, self.run_id or "",
                self.item_id, self.retraction.fact_id)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["level"] = self.level
        d["retraction"] = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in d["retraction"].items()}
        return d


# ----------------------------------------------------------------------------------------------- retractions


def _value_text(f) -> str:
    """The value as the source wrote it when known ("7.4 %"), else the stored value, rounded ("57.38 mmol/mol")."""
    v = f.value
    if f.original_value not in (None, "") and f.original_unit:
        return f"{f.original_value} {f.original_unit}"
    if isinstance(v, dict):
        parts = [str(x) for x in v.values() if x not in (None, "")]
        text = ", ".join(parts)
    elif isinstance(v, float):
        text = f"{v:.4g}"
    elif v is None:
        text = ""
    else:
        text = str(v)
    if f.unit and text:
        text += f" {f.unit}"
    if f.assertion == "absent":
        text = ("no " + text).strip()
    return text


def _label(ctx, concept_id: str) -> str:
    c = ctx.registry.get(concept_id) if getattr(ctx, "registry", None) is not None else None
    name = c.name if c is not None else concept_id.removeprefix("c.").replace("_", " ")
    return name[:1].upper() + name[1:]


def retractions(ctx, person_id: str) -> dict[str, Retraction]:
    """Evidence facts of one person whose latest version is superseded with no successor, by fact id."""
    latest = {}
    for f in ctx.factstore.versions(person_id):
        if f.fact_id not in latest or f.version > latest[f.fact_id].version:
            latest[f.fact_id] = f
    corrected_by = {}
    for f in latest.values():
        old = (f.attributes or {}).get("corrects")
        if old and f.superseded_at is None:
            corrected_by[old] = f
    out = {}
    for fid, f in latest.items():
        if f.superseded_at is None or f.is_inferred:
            continue
        rep = corrected_by.get(fid)
        out[fid] = Retraction(fact_id=fid, concept_id=f.concept_id, label=_label(ctx, f.concept_id),
                              value=_value_text(f), recorded_at=f.recorded_at, retracted_at=f.superseded_at,
                              reason="corrected" if rep else "entered in error",
                              replaced_by=rep.fact_id if rep else None,
                              replacement_value=_value_text(rep) if rep else None)
    return out


# ----------------------------------------------------------------------------------------------- citations


def _entry_text(e: dict) -> str:
    for p in e.get("panel_items") or []:
        t = p.get("person_text") or p.get("why") or p.get("target")
        if t:
            return str(t)
    for ri in e.get("rule_items") or []:
        r = ri.get("rule") or {}
        if r.get("action_text_doctor"):
            return str(r["action_text_doctor"])
    return e.get("entry_id", "")


def entry_citations(e: dict, alias: dict[str, str]) -> dict[str, list[str]]:
    """fact id -> how this plan entry cites it ("panel", "rule <id>"), resolved the way write-back resolves cites."""
    out: dict[str, list[str]] = {}
    for p in e.get("panel_items") or []:
        for fid in _resolve(p.get("cites", []), alias):
            out.setdefault(fid, []).append("panel")
    for ri in e.get("rule_items") or []:
        rid = (ri.get("rule") or {}).get("rule_id", "?")
        for v in (ri.get("inputs") or {}).values():
            for fid in (v or {}).get("fact_ids", []) or []:
                if fid:
                    out.setdefault(fid, []).append(f"rule {rid}")
    return {k: list(dict.fromkeys(v)) for k, v in out.items()}


def hypothesis_citations(h: dict, alias: dict[str, str]) -> list[str]:
    return _resolve(h.get("for") or h.get("cites") or [], alias)


def _hyp_id(h: dict) -> str:
    return str(h.get("hid") or h.get("key") or h.get("name") or "?")


def _decisions(reviews: list[dict]) -> tuple[dict[str, tuple], dict[str, tuple], bool]:
    """Per entry and per hypothesis: (decision, reviewer, decided_at) from the latest review that decided it. A later
    review that leaves an item out (a corrections-only review, say) does not erase an earlier decision. Released when
    any review released the plan to the person."""
    items: dict[str, tuple] = {}
    hyps: dict[str, tuple] = {}
    released = False
    for r in reviews:
        body = r["body"]
        who, when = body.get("reviewer_id"), str(body.get("decided_at")) if body.get("decided_at") else None
        for d in body.get("items") or []:
            items[d["entry_id"]] = (d["decision"], who, when)
        for d in body.get("hypotheses") or []:
            hyps[d["hid"]] = (d["decision"], who, when)
        released = released or bool(body.get("release_to_person"))
    return items, hyps, released


# ----------------------------------------------------------------------------------------------- the check


def run_findings(ctx, rv, retracted: dict[str, Retraction] | None = None) -> list[Finding]:
    """Findings for one loaded run (act.review.decisions.RunView)."""
    from act.review.decisions import merged_alias

    if rv.plan_dict is None:
        return []
    person = rv.person_id
    retracted = retractions(ctx, person) if retracted is None else retracted
    if not retracted:
        return []
    alias = merged_alias(rv)
    items, hyps, released = _decisions(rv.reviews)
    known_at = (rv.snapshots[-1].get("known_at") if rv.snapshots else None)
    base = dict(person_id=person, run_id=rv.run_id, run_known_at=str(known_at) if known_at else None,
                released_to_person=released)
    none = (None, None, None)
    out = []
    for e in rv.plan_dict.get("entries") or []:
        dec, who, when = items.get(e["entry_id"], none)
        for fid, via in entry_citations(e, alias).items():
            if fid in retracted:
                out.append(Finding(item_kind="entry", item_id=e["entry_id"], item_text=_entry_text(e), cited_via=via,
                                   retraction=retracted[fid], decision=dec, reviewer=who, decided_at=when, **base))
    for h in rv.plan_dict.get("hypotheses") or []:
        hid = _hyp_id(h)
        dec, who, when = hyps.get(hid) or hyps.get(str(h.get("key"))) or none
        for fid in hypothesis_citations(h, alias):
            if fid in retracted:
                out.append(Finding(item_kind="hypothesis", item_id=hid, item_text=str(h.get("name") or hid),
                                   cited_via=["hypothesis"], retraction=retracted[fid], decision=dec, reviewer=who,
                                   decided_at=when, **base))
    return out


def impact(ctx, store, person_id: str | None = None) -> list[Finding]:
    """Every recommendation or hypothesis, in every run of the store (or one person's), that cites a fact retracted
    since. Worst first: approved (released before not released), then unreviewed, then declined."""
    from act.review.decisions import load_run

    people = [person_id] if person_id else sorted(set(ctx.factstore.patients()) |
                                                  {r["person_id"] for r in store.runs()})
    findings: list[Finding] = []
    for pid in people:
        retracted = retractions(ctx, pid)
        if not retracted:
            continue
        mine: list[Finding] = []
        for rec in store.runs(pid):
            rv = load_run(store, rec["run_id"])
            if rv is not None:
                mine += run_findings(ctx, rv, retracted)
        # plan / question / hypothesis facts written back to Part 1 that cite a retracted fact
        by_item = {(f.run_id, f.item_id): f for f in mine}
        latest = {}
        for f in ctx.factstore.versions(pid):
            if f.kind in _WRITTEN_BACK and (f.fact_id not in latest or f.version > latest[f.fact_id].version):
                latest[f.fact_id] = f
        for wf in latest.values():
            hit = [c for c in wf.provenance.cites if c in retracted]
            if not hit:
                continue
            val = wf.value if isinstance(wf.value, dict) else {}
            item_id = str(val.get("entry_id") or val.get("hid") or val.get("key") or wf.fact_id)
            match = by_item.get((wf.provenance.run_id, item_id))
            if match is not None:
                if wf.fact_id not in match.written_back:
                    match.written_back.append(wf.fact_id)
                continue
            for c in hit:
                mine.append(Finding(person_id=pid, run_id=None, item_kind="hypothesis" if wf.kind ==
                                    FactKind.HYPOTHESIS else "entry", item_id=item_id,
                                    item_text=str(val.get("text") or item_id), cited_via=["written-back fact"],
                                    retraction=retracted[c], written_back=[wf.fact_id]))
        findings += mine
    return sorted(findings, key=lambda f: f.sort_key)


def describe(r: Retraction) -> str:
    """'Penicillin allergy, retracted 12 Jan 2025: entered in error'"""
    what = r.label + (f" ({r.value})" if r.value else "")
    why = r.reason + (f", now {r.replacement_value}" if r.replacement_value else "")
    return f"{what}, retracted {r.retracted_at.strftime('%-d %b %Y')}: {why}"


def render_text(findings: list[Finding]) -> str:
    if not findings:
        return "No recommendation or hypothesis cites a retracted fact."
    lines = []
    for f in findings:
        head = {APPROVED: "APPROVED", UNREVIEWED: "UNREVIEWED", DECLINED: "declined"}[f.level]
        if f.level == APPROVED and f.released_to_person:
            head += ", RELEASED TO PERSON"
        lines.append(f"[{head}] {f.person_id} · run {f.run_id or '(record only)'} · {f.item_kind} {f.item_id}")
        lines.append(f"    {f.item_text}")
        lines.append(f"    cites {describe(f.retraction)}  (via {', '.join(f.cited_via)})")
        if f.decision:
            lines.append(f"    review: {f.decision} by {f.reviewer} at {str(f.decided_at)[:16]}")
        if f.written_back:
            lines.append(f"    written back to the record as {', '.join(f.written_back)}")
    counts = {lv: sum(f.level == lv for f in findings) for lv in LEVEL_ORDER}
    lines.append(f"{len(findings)} finding(s): {counts[APPROVED]} approved, {counts[UNREVIEWED]} unreviewed, "
                 f"{counts[DECLINED]} declined")
    return "\n".join(lines)
