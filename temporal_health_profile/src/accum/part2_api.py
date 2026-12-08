"""The contract Part 2 depends on (design doc section 8).

Part 2 reads evidence slices, finds gaps, requests fields, writes back inferred facts, sends documents
(answers, test results) and polls events. Part 1 never ranks, scores, flags or recommends.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from accum.backfill import coverage
from accum.events import Event
from accum.factory import build_fact
from accum.models import (INFERRED_KINDS, Fact, FactKind, FactView, IngestResult, RawDocument, TimePrecision,
                          now_utc, utc)
from accum.pipeline import commit, ingest_document as _ingest
from accum.registry.store import FieldProposal, RegistryResult


class PatientSlice(BaseModel):
    patient_id: str
    valid_at: datetime
    known_at: datetime
    facts: list[FactView]
    deltas: dict[str, list[Fact]] | None = None
    generated_at: datetime


class Gap(BaseModel):
    concept_id: str
    status: Literal["unknown", "absent", "present"]
    backfill_status: str
    last_checked: datetime | None = None
    fact_ids: list[str] = Field(default_factory=list)


class Part2API:
    def __init__(self, ctx):
        self.ctx = ctx

    # ------------------------------------------------------------------ read

    def get_patient_slice(self, patient_id: str, valid_at: datetime | None = None, known_at: datetime | None = None,
                          kinds: list[FactKind] | None = None, include_inferred: bool = False,
                          deltas_since: datetime | None = None) -> PatientSlice:
        now = now_utc()
        t, k = utc(valid_at) or now, utc(known_at) or now
        facts = self.ctx.views.as_of(patient_id, valid_at=t, known_at=k, kinds=kinds, include_inferred=include_inferred)
        deltas = None
        if deltas_since is not None:
            deltas = self.ctx.views.diff(patient_id, deltas_since, k)
            if not include_inferred:
                deltas = {name: [f for f in fs if not f.is_inferred] for name, fs in deltas.items()}
        return PatientSlice(patient_id=patient_id, valid_at=t, known_at=k, facts=facts, deltas=deltas,
                            generated_at=now)

    def deltas_since(self, patient_id: str, since: datetime) -> dict[str, list[Fact]]:
        return self.get_patient_slice(patient_id, deltas_since=since).deltas or {}

    def get_gaps(self, patient_id: str, concept_ids: list[str], include_known: bool = False) -> list[Gap]:
        """Concepts with no evidence for this patient (status unknown). include_known=True also returns
        concepts that are documented present/absent."""
        believed = self.ctx.views.evidence(self.ctx.views.as_known_at(patient_id, now_utc()))
        out = []
        for cid in concept_ids:
            hits = [v.fact for v in believed if v.fact.concept_id == cid and v.fact.subject == "patient"]
            if hits:
                latest = max(hits, key=lambda f: (f.valid_from.isoformat() if f.valid_from else "",
                                                  f.recorded_at.isoformat()))
                status = "present" if latest.assertion in ("present", "possible") else (
                    "absent" if latest.assertion == "absent" else "unknown")
            else:
                status = "unknown"
            bstatus, checked = coverage(self.ctx, patient_id, cid)
            gap = Gap(concept_id=cid, status=status, backfill_status=bstatus, last_checked=utc(checked),
                      fact_ids=[f.fact_id for f in hits])
            if include_known or status == "unknown":
                out.append(gap)
        return out

    # ------------------------------------------------------------------ schema (channel 1)

    def request_fields(self, proposals: list[FieldProposal | dict], requested_by: str, reason: str,
                       wait_seconds: float | None = None, patients: list[str] | None = None) -> list[RegistryResult]:
        """Add concepts (active). With wait_seconds (Part 2 change R3) the backfill for each resulting live
        concept, or for the existing concept an exact-duplicate proposal points to, runs synchronously in a worker
        thread joined with that timeout; the new fact ids are returned on each result."""
        results = [self.ctx.registry.add(p, created_by=requested_by, reason=reason, initial_status="active")
                   for p in proposals]
        if wait_seconds is None:
            return results
        import threading

        from accum.backfill import run_backfill

        for r in results:
            cid = r.concept_id if r.status in ("active", "provisional") else (
                r.pointer if r.status == "rejected" and r.pointer else None)
            if cid is None:
                r.backfill_status = "not_run"
                continue
            box: dict = {}
            row = self.ctx.jobs.execute("SELECT job_id FROM backfill_jobs WHERE concept_id=? AND status='queued' "
                                        "ORDER BY job_id DESC LIMIT 1", (cid,)).fetchone()
            job_id = row[0] if row else None

            def work(cid=cid, box=box, job_id=job_id):
                try:
                    box["report"] = run_backfill(self.ctx, cid, patients=patients, strict=False, job_id=job_id)
                except Exception as ex:  # noqa: BLE001 - reported on the result
                    box["error"] = ex

            th = threading.Thread(target=work, daemon=True)
            th.start()
            th.join(wait_seconds)
            if th.is_alive():
                r.backfill_status = "timeout"
            elif "error" in box:
                r.backfill_status = f"error: {box['error']}"
            else:
                rep = box["report"]
                r.new_fact_ids = list(rep.facts_written)
                r.backfill_status = "incomplete" if rep.incomplete else "done"
        return results

    # ------------------------------------------------------------------ write-back (channel 4)

    def write_inferred(self, patient_id: str, kind: Literal["hypothesis", "plan", "question"], payload: dict,
                       cites: list[str], run_id: str) -> str:
        k = FactKind(kind)
        if k not in (FactKind.HYPOTHESIS, FactKind.PLAN, FactKind.QUESTION):
            raise ValueError(f"write_inferred cannot write kind {kind}")
        if not cites:
            raise ValueError("write_inferred requires at least one cited evidence fact")
        held = {}
        for f in self.ctx.factstore.versions(patient_id):
            if f.fact_id not in held or f.version > held[f.fact_id].version:
                held[f.fact_id] = f
        for c in cites:
            if c not in held:
                raise ValueError(f"cited fact {c} does not exist for {patient_id}")
            if held[c].kind in INFERRED_KINDS:
                raise ValueError(f"cited fact {c} is inferred ({held[c].kind.value}); only evidence may be cited")
        now = now_utc()
        text = str(payload.get("text", ""))
        value = {"text": text, **{k2: v for k2, v in payload.items() if k2 != "text"}}
        fact = build_fact(
            patient_id=patient_id, concept_id=f"c.{kind}", kind=k, assertion="possible" if k == FactKind.HYPOTHESIS else "present",
            value=value, valid_from=now, valid_precision=TimePrecision.EXACT, recorded_at=now,
            doc_id=f"reasoner:{run_id}", extractor="reasoner", run_id=run_id, label_role="input",
            schema_version=self.ctx.registry.version, cites=list(cites),
        )
        commit(self.ctx, None, [fact], at=now)
        return fact.fact_id

    # ------------------------------------------------------------------ documents (channel 3)

    def ingest_document(self, doc: RawDocument, **kw) -> IngestResult:
        return _ingest(self.ctx, doc, **kw)

    def submit_document(self, content: str, **meta) -> IngestResult:
        doc, created = self.ctx.rawstore.put(content, **meta)
        res = _ingest(self.ctx, doc)
        res.duplicate = res.duplicate or not created
        return res

    # ------------------------------------------------------------------ events

    def poll_events(self, since_event_id: int | None = None) -> list[Event]:
        return self.ctx.outbox.poll(since_event_id)


# Module-level functions matching the section 8 signatures, bound to a configured context.
_api: Part2API | None = None


def configure(ctx) -> Part2API:
    global _api
    _api = Part2API(ctx)
    return _api


def _a() -> Part2API:
    if _api is None:
        raise RuntimeError("call part2_api.configure(ctx) first")
    return _api


def get_patient_slice(patient_id, valid_at=None, known_at=None, kinds=None, include_inferred=False, deltas_since=None):
    return _a().get_patient_slice(patient_id, valid_at, known_at, kinds, include_inferred, deltas_since)


def get_gaps(patient_id, concept_ids):
    return _a().get_gaps(patient_id, concept_ids)


def request_fields(proposals, requested_by, reason, wait_seconds=None):
    return _a().request_fields(proposals, requested_by, reason, wait_seconds=wait_seconds)


def write_inferred(patient_id, kind, payload, cites, run_id):
    return _a().write_inferred(patient_id, kind, payload, cites, run_id)


def ingest_document(doc):
    return _a().ingest_document(doc)


def poll_events(since_event_id=None):
    return _a().poll_events(since_event_id)
