"""Transactional-ish outbox: one event per committed change, polled by Part 2."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from accum.models import now_utc

EVENT_TYPES = {
    "new_fact", "closed_fact", "superseded_fact", "schema_changed", "backfill_done", "backfill_incomplete",
    "review_requested", "concept_activated", "reconcile_conflict",
}


class Event(BaseModel):
    event_id: int
    type: str
    patient_id: str | None
    fact_id: str | None
    payload: dict[str, Any]
    at: datetime


class Outbox:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, patient_id TEXT, fact_id TEXT,
                payload TEXT NOT NULL, at TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS ev_no_update BEFORE UPDATE ON events
            BEGIN SELECT RAISE(ABORT, 'outbox is append-only'); END;
            """
        )

    def emit(self, type: str, *, patient_id: str | None = None, fact_id: str | None = None,
             payload: dict[str, Any] | None = None, at: datetime | None = None) -> int:
        if type not in EVENT_TYPES:
            raise ValueError(f"unknown event type {type}")
        with self.db:
            cur = self.db.execute(
                "INSERT INTO events (type, patient_id, fact_id, payload, at) VALUES (?,?,?,?,?)",
                (type, patient_id, fact_id, json.dumps(payload or {}, default=str), (at or now_utc()).isoformat()),
            )
        return int(cur.lastrowid)

    def poll(self, since_event_id: int | None = None, types: set[str] | None = None) -> list[Event]:
        rows = self.db.execute(
            "SELECT event_id, type, patient_id, fact_id, payload, at FROM events WHERE event_id > ? ORDER BY event_id",
            (since_event_id or 0,),
        ).fetchall()
        out = [Event(event_id=r[0], type=r[1], patient_id=r[2], fact_id=r[3], payload=json.loads(r[4]), at=r[5])
               for r in rows]
        return [e for e in out if not types or e.type in types]

    def count(self, type: str | None = None) -> int:
        if type:
            return self.db.execute("SELECT count(*) FROM events WHERE type=?", (type,)).fetchone()[0]
        return self.db.execute("SELECT count(*) FROM events").fetchone()[0]

    def last_id(self) -> int:
        return int(self.db.execute("SELECT coalesce(max(event_id), 0) FROM events").fetchone()[0])
