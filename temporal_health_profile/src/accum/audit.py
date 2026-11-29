"""Firewall and bias audit checks (design doc 7.2-7.3, tests F1-F10). Used by the tests and eval/run_eval.py."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from accum.models import FactKind, LabelRole

# Names of clinical derivatives Part 1 must never compute (P8).
DERIVED_PATTERNS = re.compile(r"egfr|ckd[-_ ]?epi|mdrd|risk[-_ ]?score|ascvd|framingham|homa[-_ ]?ir|\bbmi\b|"
                              r"friedewald[-_ ]?computed|anion[-_ ]?gap|corrected[-_ ]?calcium", re.I)
FLAG_WORDS = {"high", "low", "abnormal", "critical", "h", "l", "hh", "ll", "normal"}


@dataclass
class Check:
    id: str
    name: str
    passed: bool
    detail: str = ""
    count: int | None = None


@dataclass
class AuditReport:
    checks: list[Check] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)


def _latest_all(store):
    out = {}
    for f in store.all_versions():
        k = (f.patient_id, f.fact_id)
        if k not in out or f.version > out[k].version:
            out[k] = f
    return list(out.values())


def f4_no_reported_action_lab_links(ctx) -> Check:
    n = ctx.factstore.foreign_edge_count()
    cites = [f for f in ctx.factstore.all_versions() if f.label_role == LabelRole.REPORTED_ACTION and f.provenance.cites]
    return Check("F4", "No edge links a reported action to a lab fact", n == 0 and not cites,
                 f"foreign edges={n}, reported_action facts with links={len(cites)}", n + len(cites))


def f5_one_doc_per_nhanes_patient(ctx) -> Check:
    bad = [p for p in ctx.rawstore.patients("NH1720-") if ctx.rawstore.count(p) != 1]
    n = len(ctx.rawstore.patients("NH1720-"))
    return Check("F5", "Every NH1720-* patient has exactly one raw document", not bad,
                 f"{n} NHANES patients; violations={bad[:5]}", len(bad))


def f7_no_imputed(ctx) -> Check:
    n = sum(1 for f in ctx.factstore.all_versions() if f.kind == FactKind.IMPUTED)
    return Check("F7", "Zero facts of kind imputed in the graph", n == 0, f"imputed facts={n}", n)


def f8_synthea_synthetic(ctx) -> Check:
    docs = [d for d in ctx.rawstore.list() if d.source.lower().startswith("synthea")]
    bad = [d.doc_id for d in docs if not d.synthetic]
    detail = (f"{len(docs)} Synthea documents; non-synthetic={len(bad)}" if docs
              else "Synthea not ingested (optional source); rule enforced: eval excludes source=synthea from reasoning metrics")
    return Check("F8", "Synthea documents are synthetic and excluded from reasoning metrics", not bad, detail, len(bad))


def f9_no_demographic_inputs_no_derivatives(ctx) -> Check:
    facts = _latest_all(ctx.factstore)
    demo_ids = {f.fact_id for f in facts if f.kind == FactKind.DEMOGRAPHIC}
    citing = [f.fact_id for f in facts if set(f.provenance.cites) & demo_ids]
    derived = [f.concept_id for f in facts if DERIVED_PATTERNS.search(f.concept_id)]
    derived += [c.concept_id for c in ctx.registry.latest() if DERIVED_PATTERNS.search(c.concept_id + " " + c.name)]
    flagged = [f.fact_id for f in facts if {x.lower() for x in f.flags} & FLAG_WORDS]
    race_used = [f.fact_id for f in facts if f.concept_id == "c.race_ethnicity"
                 and f.attributes.get("use_policy") not in (None, "no_biological_inference")]
    n = len(citing) + len(derived) + len(flagged) + len(race_used)
    return Check("F9", "No demographic-derived inputs; no clinical derivatives, scores or flags", n == 0,
                 f"cites-demographic={len(citing)}, derived concepts={sorted(set(derived))[:5]}, "
                 f"high/low flags={len(flagged)}, race without policy={len(race_used)}", n)


def f10_reference_ranges_from_source(ctx) -> Check:
    bad = []
    n_with = 0
    for f in _latest_all(ctx.factstore):
        if not f.reference_range:
            continue
        n_with += 1
        doc = ctx.rawstore.get(f.provenance.doc_id)
        text = ctx.rawstore.text(doc.doc_id) if doc else ""
        if f.reference_range not in text:
            bad.append(f.fact_id)
    return Check("F10", "No reference_range unless the source document contains it", not bad,
                 f"facts with a range={n_with}; invented={len(bad)}", len(bad))


def bias_audit(ctx) -> AuditReport:
    return AuditReport([f4_no_reported_action_lab_links(ctx), f5_one_doc_per_nhanes_patient(ctx), f7_no_imputed(ctx),
                        f8_synthea_synthetic(ctx), f9_no_demographic_inputs_no_derivatives(ctx),
                        f10_reference_ranges_from_source(ctx)])


def firewall_leaks(ctx, mask) -> tuple[int, int]:
    """(facts in the graph that the mask should have withheld, facts held in the eval store for this mask)."""
    leaks = 0
    for f in ctx.factstore.all_versions():
        doc = ctx.rawstore.get(f.provenance.doc_id)
        if mask.withholds(f, doc):
            leaks += 1
    return leaks, ctx.evalstore.withheld_count(mask.name)
