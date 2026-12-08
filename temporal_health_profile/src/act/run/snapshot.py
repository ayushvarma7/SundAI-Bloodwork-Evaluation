"""Freeze one input snapshot per run (designdoc2 P2-4, Q3): slice + gaps + cards + rule variables + versions."""
from __future__ import annotations

from datetime import datetime

from accum.ids import canonical_json, sha256_hex
from accum.models import now_utc, utc
from act.context.builder import select
from act.contracts import Snapshot
from act.rules_adapter.variables import VariableBuilder

INFERRED = {"hypothesis", "plan", "question", "imputed"}


def _alias(facts: list[dict]) -> dict[str, str]:
    order = sorted(facts, key=lambda f: (f.get("valid_from") or "", f["concept_id"], f["fact_id"]))
    return {f"f{i}": f["fact_id"] for i, f in enumerate(order, start=1)}


def concept_meta(registry, concept_ids: set[str]) -> dict[str, dict]:
    out = {}
    for cid in sorted(concept_ids):
        c = registry.get(cid)
        if c is None:
            continue
        out[cid] = {"name": c.name, "kind": c.kind.value, "status": c.status, "canonical_unit": c.canonical_unit,
                    "ontology": {k: v for k, v in c.ontology.items() if v}}
    return out


def _config_versions(cfg) -> dict[str, str]:
    """File hashes keyed by path. A configuration copied elsewhere (outside the project root, so keyed by absolute
    path) is keyed as `config/<relative path>`, so identical files give the same snapshot_id wherever they live."""
    root = str(cfg.dir).rstrip("/") + "/"
    return {("config/" + k[len(root):] if k.startswith(root) else k): v for k, v in cfg.config_versions.items()}


def _identity(body: dict) -> dict:
    """What snapshot_id hashes: the body minus Part 1's ingestion-run bookkeeping (provenance.run_id is a fresh
    random id per ingestion run, not evidence). Same evidence + same configuration -> same id across workspaces,
    which also keeps prompt nonces, and so the record/replay cache keys, stable (R5)."""
    def strip(v: dict) -> dict:
        prov = {k: x for k, x in v["fact"].get("provenance", {}).items() if k != "run_id"}
        return {**v, "fact": {**v["fact"], "provenance": prov}}
    return {**body, "slice": {**body["slice"], "facts": [strip(v) for v in body["slice"]["facts"]]}}


def build_snapshot(api, cfg, person_id: str, *, valid_at: datetime | None = None, known_at: datetime | None = None,
                   parent: str | None = None, focus: str | None = None, last_run_at: datetime | None = None) -> Snapshot:
    now = now_utc()
    k = utc(known_at) or now
    t = utc(valid_at) or k
    sl = api.get_patient_slice(person_id, valid_at=t, known_at=k, include_inferred=False)
    views = [v.model_dump(mode="json") for v in sl.facts if v.fact.kind.value not in INFERRED]
    facts = [v["fact"] for v in views]
    docs = {}
    for f in facts:
        did = f["provenance"]["doc_id"]
        if did not in docs:
            d = api.ctx.rawstore.get(did)
            docs[did] = {"doc_type": d.doc_type if d else None,
                         "authored_at": d.authored_at.isoformat() if d and d.authored_at else None}
    meas_docs = sorted({f["provenance"]["doc_id"] for f in facts if f["kind"] == "measurement"},
                       key=lambda x: (docs[x]["authored_at"] or "", x))
    slice_ = {"patient_id": person_id, "valid_at": t.isoformat(), "known_at": k.isoformat(), "facts": views,
              "docs": docs, "draw_alias": {doc: f"d{i}" for i, doc in enumerate(meas_docs, start=1)}}
    gaps = [g.model_dump(mode="json") for g in api.get_gaps(person_id, list(cfg.triage.get("gap_concepts", [])))]
    concepts = concept_meta(api.ctx.registry, {f["concept_id"] for f in facts} | {g["concept_id"] for g in gaps})
    cards = select(cfg.cards, facts, t, concepts=concepts,
                   max_per_domain=int(cfg.cards_cfg.get("max_cards_per_domain", 3)))
    payloads = {key: cfg.cards[key] for key in cards}
    variables = VariableBuilder(cfg.variables, cfg.dir).build(facts, t)
    body = {
        "parent_snapshot_id": parent, "person_id": person_id, "known_at": k.isoformat(), "valid_at": t.isoformat(),
        "slice": slice_, "gaps": gaps, "cards": cards, "card_payloads": payloads,
        "variables": {n: v.model_dump(mode="json") for n, v in variables.items()},
        "config_versions": _config_versions(cfg), "fact_alias": _alias(facts), "concepts": concepts, "focus": focus,
        "last_run_at": last_run_at.isoformat() if last_run_at else None,
    }
    sid = "s-" + sha256_hex(canonical_json(_identity(body)))[:20]
    return Snapshot(snapshot_id=sid, created_at=now, **{**body, "variables": variables})


def llm_view(snapshot: Snapshot, sensitive_concepts: set[str], extras: dict):
    """The LLM-side view: drops sensitive concepts (Q9) and carries triage outputs; no variables, no rules."""
    from act.contracts import SnapshotLLMView

    facts = tuple(f for f in snapshot.facts() if f["concept_id"] not in sensitive_concepts)
    keep = {f["fact_id"] for f in facts}
    alias = {a: fid for a, fid in snapshot.fact_alias.items() if fid in keep}
    concepts = {c: m for c, m in snapshot.concepts.items() if c not in sensitive_concepts}
    ex = {"doc_types": {d: m["doc_type"] for d, m in snapshot.slice.get("docs", {}).items()},
          "draw_alias": snapshot.slice.get("draw_alias", {}), **extras}
    return SnapshotLLMView(
        snapshot_id=snapshot.snapshot_id, person_id=snapshot.person_id, valid_at=snapshot.valid_at,
        known_at=snapshot.known_at, facts=facts, fact_alias=alias, concepts=concepts, gaps=tuple(snapshot.gaps),
        cards=tuple(snapshot.cards), card_payloads=dict(snapshot.card_payloads), focus=snapshot.focus,
        last_run_at=snapshot.last_run_at, extras=ex)
