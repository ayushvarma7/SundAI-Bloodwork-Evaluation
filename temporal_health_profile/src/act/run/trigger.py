"""When to run (designdoc2 P2-4): batch Part 1 outbox events per person in a quiet window, filter out
self-triggers and decision-only clinician reviews, plus schedule and manual triggers."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from accum.models import now_utc, utc

INFERRED = {"hypothesis", "plan", "question", "imputed"}


@dataclass
class RunRequest:
    person_id: str
    trigger: dict
    focus: str | None = None


@dataclass
class _Pending:
    event_ids: list[int] = field(default_factory=list)
    first_seen: datetime | None = None
    last_seen: datetime | None = None


class Trigger:
    def __init__(self, api, cfg_trigger: dict, store):
        self.api = api
        self.cfg = cfg_trigger
        self.store = store
        self.pending: dict[str, _Pending] = {}
        self.ignored: list[dict] = []

    def wants(self, ev) -> tuple[bool, str]:
        c = self.cfg
        p = ev.payload or {}
        if ev.type not in c.get("run_on", []):
            return False, f"type {ev.type} not in run_on"
        if ev.patient_id is None:
            return False, "no patient"
        kind = p.get("kind")
        if kind in c.get("ignore_kinds", []) or kind in INFERRED:
            return False, f"kind {kind} ignored (no self-trigger)"
        if p.get("source") in c.get("ignore_sources", []):
            return False, f"source {p.get('source')} ignored"
        if p.get("doc_type") in c.get("ignore_doc_types_unless_new_data", []):
            if kind == "clinician_assessment":
                return False, "decision-only clinician review"
            # ADR P2-010: hypothesis rule-outs and confirms (c.condition, absent or present) are decisions too
            if ev.type == "new_fact" and p.get("concept_id") == "c.condition":
                return False, "decision-only clinician review"
            return True, "clinician review changed data"
        return True, "ok"

    def poll(self, now: datetime | None = None) -> list[RunRequest]:
        now = utc(now) or now_utc()
        last = self.store.last_event_id()
        events = self.api.poll_events(last)
        for ev in events:
            ok, why = self.wants(ev)
            if not ok:
                self.ignored.append({"event_id": ev.event_id, "why": why})
                continue
            pend = self.pending.setdefault(ev.patient_id, _Pending())
            pend.event_ids.append(ev.event_id)
            pend.first_seen = pend.first_seen or now
            pend.last_seen = now
        if events:
            self.store.set_last_event_id(events[-1].event_id)
        window = timedelta(seconds=int(self.cfg.get("batch_seconds", 120)))
        due = []
        for pid, pend in sorted(self.pending.items()):
            if pend.last_seen is not None and now - pend.last_seen >= window:
                due.append(RunRequest(pid, {"events": list(pend.event_ids)}))
        for r in due:
            del self.pending[r.person_id]
        return due

    def manual(self, person_id: str, question: str | None = None) -> RunRequest:
        return RunRequest(person_id, {"manual": question or ""}, focus=question)

    def scheduled(self, person_id: str, last_run_at: datetime | None, now: datetime | None = None) -> RunRequest | None:
        days = self.cfg.get("schedule_days")
        now = utc(now) or now_utc()
        if not days:
            return None
        if last_run_at is None or now - utc(last_run_at) >= timedelta(days=int(days)):
            return RunRequest(person_id, {"schedule": f"every {days} days"})
        return None
