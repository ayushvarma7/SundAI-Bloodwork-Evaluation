"""FB6: doctor needs, adjudicator data requests and clinician field requests -> Part 1 schema registry.

Doctor needs are votes: a field is activated (request_fields, then backfill) only once it has been needed in at
least `min_need_votes` distinct runs, or at once when a clinician requests it. Activation goes through Part 1's
registry dedupe and policy. Append-only SQLite."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from accum.models import now_utc

_SCHEMA = """
CREATE TABLE IF NOT EXISTS need_votes (seq INTEGER PRIMARY KEY AUTOINCREMENT, field TEXT, run_id TEXT,
  person_id TEXT, requested_by TEXT, body TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS need_activations (field TEXT PRIMARY KEY, concept_id TEXT, status TEXT, body TEXT, at TEXT);
"""


def norm(field: str) -> str:
    return "_".join(field.lower().replace("-", " ").split())


class NeedTracker:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(Path(path), check_same_thread=False)
        self.db.executescript(_SCHEMA)

    def record(self, run_id: str, person_id: str, needs: list[dict], requested_by: str = "panel") -> None:
        with self.db:
            for n in needs:
                self.db.execute("INSERT INTO need_votes (field, run_id, person_id, requested_by, body, at) "
                                "VALUES (?,?,?,?,?,?)", (norm(n["field"]), run_id, person_id, requested_by,
                                                         json.dumps(n, default=str), now_utc().isoformat()))

    def votes(self, field: str) -> int:
        return self.db.execute("SELECT count(DISTINCT run_id) FROM need_votes WHERE field=?",
                               (norm(field),)).fetchone()[0]

    def activated(self, field: str) -> dict | None:
        r = self.db.execute("SELECT concept_id, status, body FROM need_activations WHERE field=?",
                            (norm(field),)).fetchone()
        return {"concept_id": r[0], "status": r[1], **json.loads(r[2])} if r else None

    def due(self, min_votes: int) -> list[dict]:
        rows = self.db.execute("SELECT field, count(DISTINCT run_id), max(body) FROM need_votes "
                               "WHERE requested_by != 'clinician' GROUP BY field").fetchall()
        clin = self.db.execute("SELECT field, max(body) FROM need_votes WHERE requested_by='clinician' "
                               "GROUP BY field").fetchall()
        out = {f: json.loads(b) for f, c, b in rows if c >= min_votes}
        out.update({f: json.loads(b) for f, b in clin})
        return [dict(v, field=f) for f, v in sorted(out.items()) if self.activated(f) is None]

    def activate_due(self, api, min_votes: int, *, wait_seconds: float | None = 30,
                     patients: list[str] | None = None) -> list[dict]:
        done = []
        for n in self.due(min_votes):
            kind = n.get("kind") if n.get("kind") in ("measurement", "state", "event", "reported") else "reported"
            prop = {"name": n["field"].replace("_", " "), "description": n.get("description") or n["field"], "kind": kind}
            res = api.request_fields([prop], requested_by=f"part2:needs:{n['field']}",
                                     reason=n.get("why") or "needed by the panel", wait_seconds=wait_seconds,
                                     patients=patients)[0]
            body = {"registry_status": res.status, "backfill_status": getattr(res, "backfill_status", None),
                    "new_fact_ids": list(getattr(res, "new_fact_ids", []) or []), "votes": self.votes(n["field"])}
            cid = res.concept_id or getattr(res, "pointer", None)
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO need_activations VALUES (?,?,?,?,?)",
                                (norm(n["field"]), cid, res.status, json.dumps(body, default=str), now_utc().isoformat()))
            done.append({"field": n["field"], "concept_id": cid, **body})
        return done
