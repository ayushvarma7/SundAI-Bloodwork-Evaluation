"""Backfill (Phase 10): when a concept goes live, re-read old raw documents for it.

Hits are dated at the old document's time (valid time) and recorded now (system time): the bitemporal payoff.
Documents that do not mention the concept produce nothing: silence stays unknown, never absent.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from accum import config
from accum.embeddings import cosine
from accum.ids import run_id as new_run_id
from accum.models import RawDocument, now_utc
from accum.pipeline import commit

TEXT_DOC_TYPES = ("clinic_note", "lab_report", "patient_answer", "device_export")
_STOP = {"the", "and", "for", "with", "from", "level", "score", "test", "status", "history", "reported", "patient"}


@dataclass
class BackfillReport:
    concept_id: str
    job_id: int | None
    run_id: str
    candidates: list[str] = field(default_factory=list)
    processed: list[str] = field(default_factory=list)
    facts_written: list[str] = field(default_factory=list)
    incomplete: bool = False
    patients: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def search_terms(concept) -> list[str]:
    names = [concept.name.replace("_", " "), *concept.aliases]
    words = [w for n in names for w in set(re.findall(r"[a-z0-9]+", n.lower())) if len(w) >= 3 and w not in _STOP]
    common = [w for w, c in Counter(words).items() if c >= max(2, (len(names) + 1) // 2)]
    return list(dict.fromkeys([*names, *common]))


def candidates(ctx, concept, patients: list[str] | None, floor: float = 0.62) -> list[RawDocument]:
    """Full-text search on name + aliases (+ shared head words), plus embedding search on the description."""
    terms = search_terms(concept)
    scope = patients or ctx.rawstore.patients()
    found: dict[str, tuple[float, RawDocument]] = {}
    for pid in scope:
        for d in ctx.rawstore.search(terms, pid):
            if d.doc_type in TEXT_DOC_TYPES:
                found[d.doc_id] = (2.0, d)
    qv = ctx.embedder.embed([f"{concept.name}: {concept.description}"])[0]
    model = getattr(ctx.embedder, "name", "embedder")
    for pid in scope:
        for d in ctx.rawstore.list(patient_id=pid):
            if d.doc_type not in TEXT_DOC_TYPES or d.doc_id in found:
                continue
            v = ctx.rawstore.embedding(d.doc_id, model)
            if v is None:
                v = ctx.embedder.embed([ctx.rawstore.text(d.doc_id)])[0]
                ctx.rawstore.put_embedding(d.doc_id, model, v)
            s = cosine(qv, v)
            if s >= floor:
                found[d.doc_id] = (s, d)
    ranked = sorted(found.values(), key=lambda x: (-x[0], x[1].authored_at or datetime.min, x[1].doc_id))
    return [d for _, d in ranked]


def run_backfill(ctx, concept_id: str, *, patients: list[str] | None = None, max_docs: int | None = None,
                 mode: str | None = None, job_id: int | None = None, at: datetime | None = None,
                 strict: bool = True) -> BackfillReport:
    """strict=False (used by the UI): a document the LLM cannot read now (no key / no cache / refusal) is left
    unprocessed and the job is marked incomplete instead of raising."""
    from accum.ingest.unstructured.notes import NotesExtractor
    from accum.llm_cache import CacheMiss, LLMRefused, LLMUnavailable

    concept = ctx.registry.get(concept_id)
    if concept is None or not concept.is_live:
        raise ValueError(f"{concept_id} is not a live concept")
    k = int(max_docs if max_docs is not None else config.get("backfill_max_docs", 20))
    at = at or now_utc()
    rid = new_run_id("backfill")
    report = BackfillReport(concept_id, job_id, rid, patients=sorted(patients or ctx.rawstore.patients()))
    cands = candidates(ctx, concept, patients)
    report.candidates = [d.doc_id for d in cands]
    report.incomplete = len(cands) > k
    extractor = ctx.extras.setdefault("notes_extractor", NotesExtractor(ctx))
    unread: list[RawDocument] = list(cands[k:])
    for doc in cands[:k]:
        try:
            facts = extractor.extract_concept(doc, concept, run_id=rid, at=at, mode=mode)
        except (CacheMiss, LLMUnavailable, LLMRefused) as ex:
            if strict:
                raise
            report.errors.append(f"{doc.doc_id}: {type(ex).__name__}")
            unread.append(doc)
            continue
        res = commit(ctx, doc, facts, at=at)
        report.processed.append(doc.doc_id)
        report.facts_written += res.facts_written
    report.incomplete = bool(unread)

    skipped = {d.patient_id for d in unread}  # patients with at least one unread candidate
    with ctx.jobs:
        for pid in report.patients:
            ctx.jobs.execute(
                "INSERT OR REPLACE INTO backfill_coverage VALUES (?,?,?,?,?)",
                (pid, concept_id, "incomplete" if pid in skipped else "complete", job_id, at.isoformat()),
            )
        if job_id is not None:
            ctx.jobs.execute(
                "UPDATE backfill_jobs SET status=?, finished_at=?, run_id=?, candidates=?, processed=?, "
                "facts_written=?, incomplete=? WHERE job_id=?",
                ("done", at.isoformat(), rid, len(cands), len(report.processed), len(report.facts_written),
                 int(report.incomplete), job_id),
            )
    if report.incomplete:
        ctx.outbox.emit("backfill_incomplete", payload={"concept_id": concept_id, "candidates": len(cands),
                                                         "processed": len(report.processed), "max_docs": k,
                                                         "run_id": rid})
    ctx.outbox.emit("backfill_done", payload={"concept_id": concept_id, "run_id": rid, "job_id": job_id,
                                              "processed": len(report.processed),
                                              "facts_written": len(report.facts_written),
                                              "incomplete": report.incomplete, "errors": report.errors})
    return report


def queued_jobs(ctx) -> list[dict]:
    cols = ["job_id", "concept_id", "version", "patient_scope", "status", "created_at"]
    rows = ctx.jobs.execute(f"SELECT {', '.join(cols)} FROM backfill_jobs WHERE status='queued' ORDER BY job_id").fetchall()
    return [dict(zip(cols, r)) for r in rows]


def run_queued(ctx, *, patients: list[str] | None = None, mode: str | None = None,
               strict: bool = True) -> list[BackfillReport]:
    reports = []
    for job in queued_jobs(ctx):
        reports.append(run_backfill(ctx, job["concept_id"], patients=patients, mode=mode, job_id=job["job_id"],
                                    strict=strict))
    return reports


def coverage(ctx, patient_id: str, concept_id: str) -> tuple[str, str | None]:
    r = ctx.jobs.execute("SELECT status, checked_at FROM backfill_coverage WHERE patient_id=? AND concept_id=?",
                         (patient_id, concept_id)).fetchone()
    return (r[0], r[1]) if r else ("not_run", None)
