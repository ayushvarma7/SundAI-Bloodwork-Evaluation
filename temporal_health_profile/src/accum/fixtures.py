"""Synthetic patient fixtures: loading, a deterministic fixture writer (no LLM), and golden-label matching."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from accum import config, units
from accum.factory import build_fact
from accum.ids import run_id as new_run_id
from accum.models import Fact, FactKind, LabelRole, RawDocument, TimePrecision, now_utc, utc
from accum.pipeline import commit
from accum.reconcile import Correction

FIXTURE_ROOT = config.PROJECT_ROOT / "tests" / "fixtures" / "synthetic_patients"
WRITER = "fixture_writer@1"


def load_spec(patient: str, root: Path = FIXTURE_ROOT) -> dict[str, Any]:
    spec = yaml.safe_load((root / patient / "expected_facts.yaml").read_text())
    spec["_dir"] = root / patient
    return spec


def _date(v) -> datetime | None:
    if v is None:
        return None
    if isinstance(v, (date, datetime)):
        return utc(v)
    return utc(str(v))


def find_span(text: str, evidence: str) -> tuple[int, int] | None:
    i = text.lower().find(evidence.lower())
    return (i, i + len(evidence)) if i >= 0 else None


@dataclass
class LoadedPatient:
    patient_id: str
    docs: dict[str, RawDocument] = field(default_factory=dict)  # spec doc id -> RawDocument
    order: list[str] = field(default_factory=list)


def put_documents(ctx, spec: dict[str, Any], patient_id: str | None = None, today: datetime | None = None,
                  only: list[str] | None = None) -> LoadedPatient:
    pid = patient_id or spec["patient_id"]
    lp = LoadedPatient(pid)
    today = today or now_utc()
    for d in spec["documents"]:
        if only and d["id"] not in only:
            continue
        text = (spec["_dir"] / d["file"]).read_text()
        received = today if d.get("received_at") == "today" else _date(d["received_at"])
        doc, _ = ctx.rawstore.put(
            text, patient_id=pid, doc_type=d["doc_type"], authored_at=_date(d["authored_at"]),
            authored_precision=d.get("authored_precision", "day"), source="synthetic", synthetic=True,
            licence="synthetic", received_at=received,
        )
        lp.docs[d["id"]] = doc
        lp.order.append(d["id"])
    return lp


def resolve_provisional(ctx, prov: dict[str, Any]):
    """Find a live concept by any of the golden names, or create it as the fixture writer (Part 2 fixtures)."""
    from accum.registry.store import FieldProposal

    for n in prov["names"]:
        hit = ctx.registry.find(n)
        if hit is not None and hit.is_live:
            return hit
    names = list(prov["names"])
    kind = prov.get("kind", "state")
    if kind == "measurement":
        vt: dict[str, Any] = {"value": "number", "unit": "optional"}
    else:
        vt = {"status": ["present", "absent", "unknown"]}
    scale = {"min": prov["scale"][0], "max": prov["scale"][1]} if prov.get("scale") else None
    res = ctx.registry.add(FieldProposal(
        name=names[0], aliases=names[1:], kind=kind, value_type=vt,
        canonical_unit=("{score}" if kind == "measurement" else None),
        ontology={"hpo": prov["hpo"]} if prov.get("hpo") else {}, scale=scale,
        description=f"{names[0]} (fixture concept; also called {', '.join(names[1:]) or names[0]}).",
    ), created_by="fixture_writer", reason="golden fixture", approved_by="fixture_writer")
    if res.concept_id is None and res.pointer:
        return ctx.registry.get(res.pointer)
    return ctx.registry.get(res.concept_id)


def expected_to_facts(ctx, spec: dict[str, Any], lp: LoadedPatient, doc_key: str, run_id: str,
                      provisional: bool = False) -> tuple[list[Fact], list[Correction]]:
    """Turn golden labels for one document into facts, exactly as a perfect extractor would.

    provisional=True (Part 2 fixtures) also writes golden entries whose concept is provisional, resolving or
    creating the concept through the registry. Golden `attributes` are copied onto the fact."""
    doc = lp.docs[doc_key]
    text = ctx.rawstore.text(doc.doc_id)
    facts: list[Fact] = []
    for e in spec.get("facts", []):
        if e["doc"] != doc_key or e.get("llm_only"):
            continue
        if e.get("provisional"):
            if not provisional:
                continue
            concept = resolve_provisional(ctx, e["provisional"])
        else:
            concept = ctx.registry.get(e["concept"])
        kind = FactKind(e.get("kind") or concept.kind.value)
        value = e.get("value")
        unit = e.get("unit")
        flags: list[str] = []
        original_value = original_unit = None
        if kind == FactKind.MEASUREMENT:
            n = units.normalize(concept.concept_id, value, unit, concept.canonical_unit)
            value, unit, original_value, original_unit, flags = n.value, n.unit, n.original_value, n.original_unit, n.flags
        attrs: dict[str, Any] = dict(e.get("attributes") or {})
        valid_to = _date(e.get("valid_to"))
        if kind == FactKind.STATE and valid_to is not None:
            attrs["explicit_valid_to"] = valid_to.isoformat()
        facts.append(build_fact(
            patient_id=lp.patient_id, concept_id=concept.concept_id, kind=kind, assertion=e["assertion"],
            value=value, unit=unit, original_value=original_value, original_unit=original_unit,
            reference_range=e.get("reference_range"), valid_from=_date(e.get("valid_from")), valid_to=valid_to,
            valid_precision=e.get("precision", "day"), recorded_at=doc.received_at, doc_id=doc.doc_id,
            extractor=WRITER, run_id=run_id, label_role=concept.label_role, schema_version=ctx.registry.version,
            subject=e.get("subject", "patient"), relation=e.get("relation"), span=find_span(text, e["evidence"]),
            flags=flags, attributes=attrs,
        ))
    corrections = [
        Correction(patient_id=lp.patient_id, concept_id=c["concept"], item_key=c.get("item"), subject="patient",
                   authored_at=doc.authored_at, doc_id=doc.doc_id, note=c.get("evidence", ""))
        for c in spec.get("corrections", []) if c["doc"] == doc_key
    ]
    return facts, corrections


def load_patient(ctx, patient: str, *, order: str = "forward", patient_id: str | None = None,
                 only: list[str] | None = None, today: datetime | None = None,
                 provisional: bool = False) -> LoadedPatient:
    """Deterministic fixture writer: raw documents + golden facts through the real firewall/reconciler."""
    spec = load_spec(patient)
    lp = put_documents(ctx, spec, patient_id=patient_id, today=today, only=only)
    keys = sorted(lp.order, key=lambda k: (lp.docs[k].authored_at or datetime.min, k))
    if order == "reverse":
        keys = list(reversed(keys))
    run = new_run_id("fixture")
    for k in keys:
        facts, corrections = expected_to_facts(ctx, spec, lp, k, run, provisional=provisional)
        commit(ctx, lp.docs[k], facts, corrections, at=lp.docs[k].received_at, embed=True)
    return lp


# ---------------------------------------------------------------------------- matching (test E1 and the eval)


def _norm(s: str) -> str:
    s = s.lower().replace("µ", "u").replace("μ", "u")
    s = re.sub(r"[^a-z0-9.%/ ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _tokens(s: str) -> set[str]:
    stop = {"of", "the", "a", "an", "and", "with", "mellitus", "type", "history"}
    return {t for t in _norm(s).split() if t not in stop}


def names_match(a: str, b: str) -> bool:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    ta, tb = _tokens(a), _tokens(b)
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= 0.5


def _num_close(a: float, b: float, tol: float = 0.02) -> bool:
    return abs(a - b) <= tol * max(abs(a), abs(b), 1e-9)


def value_matches(expected: Any, fact: Fact, concept_id: str | None, unit: str | None) -> bool:
    if expected is None:
        return True
    if isinstance(expected, (int, float)):
        if not isinstance(fact.value, (int, float)):
            return False
        exp = float(expected)
        if unit and fact.unit and concept_id:
            try:
                exp = units.convert(concept_id, exp, unit, fact.unit)
            except ValueError:
                pass
        return _num_close(exp, float(fact.value))
    if isinstance(expected, dict):
        got = fact.value if isinstance(fact.value, dict) else {}
        for k, v in expected.items():
            if k == "name" or k in ("to", "destination", "status"):
                if k not in got or not names_match(str(v), str(got[k])):
                    return False
            elif k in got and got[k] not in (None, ""):
                if isinstance(v, (int, float)):
                    try:
                        if not _num_close(float(v), float(got[k])):
                            return False
                    except (TypeError, ValueError):
                        return False
                elif not names_match(str(v), str(got[k])):
                    return False
        return True
    return names_match(str(expected), str(fact.value))


def _windows_overlap(e: dict, f: Fact) -> bool:
    es, ee = _date(e.get("valid_from")), _date(e.get("valid_to"))
    fs, fe = f.valid_from, f.valid_to
    # Point facts with an exact time have an open end in the fact; give them a one-day window.
    if fs is not None and fe is None and f.kind != FactKind.STATE:
        fe = fs + timedelta(days=1)
    if es is not None and ee is None and e.get("precision") == "day" and (e.get("kind") or "") != "state":
        pass
    lo_ok = es is None or fe is None or es < fe or (es == fs)
    hi_ok = ee is None or fs is None or fs < ee
    return lo_ok and hi_ok


def concept_matches(e: dict, f: Fact, registry) -> bool:
    if e.get("provisional"):
        c = registry.get(f.concept_id)
        if c is None:
            return False
        names = [c.name, *c.aliases]
        return any(names_match(n, x) for n in e["provisional"]["names"] for x in names)
    return f.concept_id == e["concept"]


def match(spec: dict[str, Any], facts: list[Fact], registry, doc_ids: dict[str, str]) -> dict[str, Any]:
    """Greedy one-to-one matching of extracted facts against golden labels."""
    expected = [e for e in spec.get("facts", [])]
    used: set[int] = set()
    tp, fn_items, matched_optional = 0, [], 0
    for e in expected:
        hit = None
        for i, f in enumerate(facts):
            if i in used or f.provenance.doc_id != doc_ids.get(e["doc"]):
                continue
            if not concept_matches(e, f, registry):
                continue
            if f.assertion != e["assertion"] or f.subject != e.get("subject", "patient"):
                continue
            if e.get("relation") and not names_match(e["relation"], f.relation or ""):
                continue
            cid = e.get("concept") or f.concept_id
            if not value_matches(e.get("value"), f, cid, e.get("unit")):
                continue
            if not _windows_overlap(e, f):
                continue
            hit = i
            break
        if hit is None:
            if not e.get("optional"):
                fn_items.append(e)
        else:
            used.add(hit)
            if e.get("optional"):
                matched_optional += 1
            else:
                tp += 1
    fp_items = [f for i, f in enumerate(facts) if i not in used]
    n_req = sum(1 for e in expected if not e.get("optional"))
    precision = (tp + matched_optional) / max(tp + matched_optional + len(fp_items), 1)
    recall = tp / max(n_req, 1)
    return {"tp": tp, "fp": len(fp_items), "fn": len(fn_items), "precision": precision, "recall": recall,
            "false_negatives": fn_items, "false_positives": fp_items}
