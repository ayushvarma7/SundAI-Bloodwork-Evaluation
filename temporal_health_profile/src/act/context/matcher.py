"""Evaluates a card's `applies_when` against a patient slice (designdoc2 section 5.4). Pure; no eval().

Grammar: all / any / not, and leaves:
  {concept, assertion}                 a fact for the concept exists with that assertion
  {concept, value_in}                  a present fact's value is in the list (dict values: any string field)
  {concept, attr, value_in}            a present fact's value[attr] or attributes[attr] is in the list
  {concept, value_contains}            a present fact's value contains one of the strings (case-insensitive;
                                       dict values: any string field). For free-text names that vary in wording
  {concept, op, value, unit?}          numeric comparison (c.age falls back to c.date_of_birth at valid_at)
  within_days: N                       restricts any concept leaf to facts with valid_from in the last N days
  {season_in: [months]}                the snapshot's valid_at month
  {phenotype_count_at_least: N}        N or more distinct present findings carrying an HPO code (ADR P2-004)
Whose fact (VibeCoded PR-012, ADR P2-011): a concept leaf matches only the person's own facts, unless it says
  subject: family_member              then only relatives' facts, optionally narrowed by
  relation_in: [mother, sister, ...]  the fact's relation (case-insensitive)
so a card about the person's own condition never fires on a relative's. Phenotype counts use the person's own
findings only.
Missing facts never match. Returns (matched, number of leaves matched) for specificity ordering.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from accum import units
from accum.models import utc

_OPS = {">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
        "==": lambda a, b: a == b, "!=": lambda a, b: a != b}


def _strings(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, dict):
        return [str(x) for x in v.values() if isinstance(x, (str, int, float)) and not isinstance(x, bool)]
    return [str(v)]


def age_at(facts: list[dict], at: datetime) -> float | None:
    for f in facts:
        if f["concept_id"] == "c.age" and isinstance(f.get("value"), (int, float)):
            return float(f["value"])
    for f in facts:
        if f["concept_id"] == "c.date_of_birth" and f.get("value"):
            try:
                dob = utc(str(f["value"]))
            except ValueError:
                continue
            return (at - dob).days / 365.25
    return None


def hpo_codes(f: dict, concepts: dict[str, dict]) -> list[str]:
    meta = concepts.get(f["concept_id"], {})
    code = (meta.get("ontology") or {}).get("hpo")
    out = [code] if code else []
    if isinstance(f.get("value"), dict) and f["value"].get("hpo"):
        out.append(str(f["value"]["hpo"]))
    return out


def _subject(f: dict) -> str:
    return f.get("subject") or "patient"


def _whose(cond: dict, facts: list[dict]) -> list[dict]:
    """The facts a leaf may look at: the person's own, or relatives' when the leaf says subject: family_member."""
    want = cond.get("subject", "patient")
    out = [f for f in facts if _subject(f) == want]
    if want == "family_member" and cond.get("relation_in"):
        rel = {str(r).strip().lower() for r in cond["relation_in"]}
        out = [f for f in out if str(f.get("relation") or "").strip().lower() in rel]
    return out


def _leaf(cond: dict, facts: list[dict], at: datetime, concepts: dict) -> bool:
    if "season_in" in cond:
        return at.month in [int(m) for m in cond["season_in"]]
    if "phenotype_count_at_least" in cond:
        codes = {c for f in facts if f.get("assertion") == "present" and _subject(f) == "patient"
                 for c in hpo_codes(f, concepts)}
        return len(codes) >= int(cond["phenotype_count_at_least"])
    cid = cond["concept"]
    cands = [f for f in _whose(cond, facts) if f["concept_id"] == cid]
    if "within_days" in cond:
        lo = at - timedelta(days=int(cond["within_days"]))
        cands = [f for f in cands if f.get("valid_from") and lo <= utc(f["valid_from"]) <= at]
    if "op" in cond:
        if cid == "c.age" and not cands and "within_days" not in cond and cond.get("subject", "patient") == "patient":
            a = age_at([f for f in facts if _subject(f) == "patient"], at)
            return a is not None and _OPS[cond["op"]](a, float(cond["value"]))
        for f in cands:
            v = f.get("value")
            if f.get("assertion") != "present" or not isinstance(v, (int, float)) or isinstance(v, bool):
                continue
            v = float(v)
            if cond.get("unit") and f.get("unit") and units.ucum(cond["unit"]) != f["unit"]:
                try:
                    v = units.convert(cid, v, f["unit"], cond["unit"])
                except ValueError:
                    continue
            if _OPS[cond["op"]](v, float(cond["value"])):
                return True
        return False
    if "value_in" in cond:
        wanted = {str(x).strip().lower() for x in cond["value_in"]}
        for f in cands:
            if f.get("assertion") != "present":
                continue
            if "attr" in cond:
                v = f["value"].get(cond["attr"]) if isinstance(f.get("value"), dict) else None
                if v is None:
                    v = (f.get("attributes") or {}).get(cond["attr"])
                vals = _strings(v)
            else:
                vals = _strings(f.get("value"))
            if any(s.strip().lower() in wanted for s in vals):
                return True
        return False
    if "value_contains" in cond:
        needles = [str(x).strip().lower() for x in cond["value_contains"]]
        for f in cands:
            if f.get("assertion") != "present":
                continue
            if any(n in s.lower() for s in _strings(f.get("value")) for n in needles):
                return True
        return False
    if "assertion" in cond:
        return any(f.get("assertion") == cond["assertion"] for f in cands)
    return bool(cands)


def evaluate(cond: dict, facts: list[dict], at: datetime, concepts: dict | None = None) -> tuple[bool, int]:
    concepts = concepts or {}
    if "all" in cond:
        res = [evaluate(c, facts, at, concepts) for c in cond["all"]]
        return all(r[0] for r in res), sum(r[1] for r in res if r[0])
    if "any" in cond:
        res = [evaluate(c, facts, at, concepts) for c in cond["any"]]
        return any(r[0] for r in res), sum(r[1] for r in res if r[0])
    if "not" in cond:
        ok, _ = evaluate(cond["not"], facts, at, concepts)
        return (not ok), 0
    ok = _leaf(cond, facts, at, concepts)
    return ok, int(ok)
