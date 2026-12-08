"""Ingestion pipeline: raw store -> route -> extract -> normalize -> firewall -> reconcile -> outbox."""
from __future__ import annotations

from datetime import datetime
from typing import Iterable

from accum.factstore.graphiti_store import fact_text
from accum.ids import run_id as new_run_id
from accum.models import IngestResult, RawDocument, now_utc
from accum.reconcile import Correction


def _processed(ctx, doc_id: str, extractor: str) -> bool:
    return ctx.jobs.execute("SELECT 1 FROM processed WHERE doc_id=? AND extractor=?", (doc_id, extractor)).fetchone() is not None


def _mark(ctx, doc_id: str, extractor: str, run_id: str) -> None:
    with ctx.jobs:
        ctx.jobs.execute("INSERT OR IGNORE INTO processed VALUES (?,?,?,?)", (doc_id, extractor, run_id, now_utc().isoformat()))


def commit(ctx, doc: RawDocument | None, facts, corrections: list[Correction] | None = None,
           at: datetime | None = None, embed: bool = False) -> IngestResult:
    """Firewall + reconcile a batch of extracted facts for one document."""
    allowed, withheld = ctx.firewall.split(facts, doc)
    embeddings = None
    if embed and allowed:
        vecs = ctx.embedder.embed([fact_text(f) for f in allowed])
        embeddings = {f.fact_id: v for f, v in zip(allowed, vecs)}
    meta = {"source": doc.source, "doc_type": doc.doc_type} if doc is not None else {"source": "reasoner", "doc_type": None}
    res = ctx.reconciler.apply(allowed, corrections or [], at=at, embeddings=embeddings, doc_meta=meta)
    return IngestResult(
        doc_id=doc.doc_id if doc else "", facts_written=res.written, facts_closed=res.closed,
        facts_superseded=res.superseded, withheld=sum(1 for f in withheld),
    )


def ingest_document(ctx, doc: RawDocument, *, force: bool = False, at: datetime | None = None,
                    llm_mode: str | None = None) -> IngestResult:
    """Extract and commit one raw document. Idempotent: a document already processed by the same extractor
    version is skipped (fact ids are deterministic too, so a forced rerun writes nothing new)."""
    at = at or doc.received_at
    if doc.doc_type == "lab_panel_row" and doc.source.startswith("nhanes"):
        from accum.ingest.structured.nhanes import EXTRACTOR, NhanesMapper

        if _processed(ctx, doc.doc_id, EXTRACTOR) and not force:
            return IngestResult(doc_id=doc.doc_id, duplicate=True)
        mapper = ctx.extras.setdefault("nhanes_mapper", NhanesMapper())
        run = new_run_id("nhanes")
        ex = mapper.extract(doc, ctx.rawstore.text(doc.doc_id), registry=ctx.registry, run_id=run, recorded_at=at)
        if ex.survey_meta:
            ctx.evalstore.put_survey_meta(doc.patient_id, ex.survey_meta, doc.source)
        res = commit(ctx, doc, ex.facts, at=at)
        _mark(ctx, doc.doc_id, EXTRACTOR, run)
        return res

    if doc.doc_type == "clinician_review":  # Part 2 R1 / FB2-FB4: deterministic, no LLM
        from accum.ingest.structured.clinician_review import EXTRACTOR as REVIEW, map_review

        if _processed(ctx, doc.doc_id, REVIEW) and not force:
            return IngestResult(doc_id=doc.doc_id, duplicate=True)
        run = new_run_id("review")
        m = map_review(ctx, doc, ctx.rawstore.text(doc.doc_id), run, recorded_at=at)
        meta = {"source": doc.source, "doc_type": doc.doc_type}
        retracted = [r["fact_id"] for r in m.retractions
                     if ctx.reconciler.retract_fact(doc.patient_id, r["fact_id"], at=at, reason=r["reason"],
                                                    by_doc=doc.doc_id, doc_meta=meta)]
        res = commit(ctx, doc, m.facts, at=at)
        res.facts_superseded = retracted + res.facts_superseded
        res.notes = m.notes
        _mark(ctx, doc.doc_id, REVIEW, run)
        return res

    # clinic_note, lab_report, patient_answer, device_export, clinician_note (FB5) -> LLM extraction
    from accum.ingest.unstructured.notes import EXTRACTOR as NOTES, NotesExtractor

    if _processed(ctx, doc.doc_id, NOTES) and not force:
        return IngestResult(doc_id=doc.doc_id, duplicate=True)
    extractor = ctx.extras.setdefault("notes_extractor", NotesExtractor(ctx))
    out = extractor.extract(doc, at=at, mode=llm_mode)
    res = commit(ctx, doc, out.facts, out.corrections, at=at, embed=True)
    res.proposals = out.proposals
    res.notes = out.notes
    _mark(ctx, doc.doc_id, NOTES, out.run_id)
    return res


def put_and_ingest(ctx, content: str | bytes, **meta) -> IngestResult:
    llm_mode = meta.pop("llm_mode", None)
    doc, created = ctx.rawstore.put(content, **meta)
    res = ingest_document(ctx, doc, llm_mode=llm_mode)
    if not created:
        res.duplicate = True
    return res


def ingest_nhanes_rows(ctx, rows: Iterable[dict[str, str]], header: list[str],
                       received_at: datetime | None = None) -> dict[str, int]:
    from accum.ingest.structured.nhanes import NhanesMapper

    mapper = ctx.extras.setdefault("nhanes_mapper", NhanesMapper())
    stats = {"rows": 0, "facts": 0, "duplicates": 0, "withheld": 0}
    for row in rows:
        doc, created = mapper.put_row(ctx.rawstore, row, header, received_at=received_at)
        res = ingest_document(ctx, doc)
        stats["rows"] += 1
        stats["facts"] += len(res.facts_written)
        stats["duplicates"] += int(res.duplicate)
        stats["withheld"] += res.withheld
    return stats
