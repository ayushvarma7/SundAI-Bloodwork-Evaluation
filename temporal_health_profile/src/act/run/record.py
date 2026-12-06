"""Append-only run store (designdoc2 P2-4): run records, snapshots, every LLM prompt and response, plans,
alerts, reviews. SQLite with triggers that block UPDATE and DELETE on every table."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from accum.models import now_utc

TABLES = {
    "run_versions": "run_id TEXT NOT NULL, seq INTEGER NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (run_id, seq)",
    "snapshots": "snapshot_id TEXT PRIMARY KEY, run_id TEXT, person_id TEXT, body TEXT NOT NULL, at TEXT NOT NULL",
    "calls": ("call_id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, role TEXT, doctor_id TEXT, pass_no INTEGER, "
              "model TEXT, prompt_version TEXT, prompt_hash TEXT, system TEXT, blocks TEXT, meta TEXT, response TEXT, "
              "tokens_in INTEGER, tokens_out INTEGER, cached_tokens INTEGER, latency_ms REAL, cache_hit INTEGER, "
              "error TEXT, at TEXT, at_ns INTEGER, reasoning TEXT"),
    "plans": "plan_id TEXT PRIMARY KEY, run_id TEXT, pass_no INTEGER, kind TEXT, body TEXT NOT NULL, at TEXT NOT NULL",
    "alerts": ("rule_id TEXT NOT NULL, snapshot_id TEXT NOT NULL, person_id TEXT, body TEXT, at TEXT, at_ns INTEGER, "
               "PRIMARY KEY (rule_id, snapshot_id)"),
    "reviews": "review_id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, body TEXT NOT NULL, at TEXT NOT NULL",
    "trigger_state": "seq INTEGER PRIMARY KEY AUTOINCREMENT, last_event_id INTEGER NOT NULL, at TEXT NOT NULL",
    "markers": "seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, name TEXT, at_ns INTEGER",
}

ADDED_COLUMNS = [("calls", "reasoning", "TEXT")]   # VibeCoded PR-009: the model's reasoning, when returned


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class RunStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        for name, cols in TABLES.items():
            self.db.execute(f"CREATE TABLE IF NOT EXISTS {name} ({cols})")
            self.db.execute(f"CREATE TRIGGER IF NOT EXISTS {name}_no_update BEFORE UPDATE ON {name} "
                            f"BEGIN SELECT RAISE(ABORT, '{name} is append-only'); END")
            self.db.execute(f"CREATE TRIGGER IF NOT EXISTS {name}_no_delete BEFORE DELETE ON {name} "
                            f"BEGIN SELECT RAISE(ABORT, '{name} is append-only'); END")
        # columns added after a store was first created (old rows read NULL; no row is changed)
        for table, col, decl in ADDED_COLUMNS:
            have = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if col not in have:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        self.db.commit()

    # ------------------------------------------------------------------ runs

    def save_run(self, record) -> None:
        body = record.model_dump_json()
        seq = self.db.execute("SELECT coalesce(max(seq), 0) + 1 FROM run_versions WHERE run_id=?",
                              (record.run_id,)).fetchone()[0]
        with self.db:
            self.db.execute("INSERT INTO run_versions VALUES (?,?,?,?,?)",
                            (record.run_id, seq, record.status, body, now_utc().isoformat()))

    def run(self, run_id: str) -> dict | None:
        r = self.db.execute("SELECT body FROM run_versions WHERE run_id=? ORDER BY seq DESC LIMIT 1", (run_id,)).fetchone()
        return json.loads(r[0]) if r else None

    def runs(self, person_id: str | None = None) -> list[dict]:
        rows = self.db.execute(
            "SELECT body FROM run_versions v WHERE seq = (SELECT max(seq) FROM run_versions w WHERE w.run_id = v.run_id) "
            "ORDER BY at").fetchall()
        out = [json.loads(r[0]) for r in rows]
        return [r for r in out if person_id is None or r["person_id"] == person_id]

    def run_versions(self, run_id: str) -> list[dict]:
        return [json.loads(r[0]) for r in self.db.execute(
            "SELECT body FROM run_versions WHERE run_id=? ORDER BY seq", (run_id,)).fetchall()]

    # ------------------------------------------------------------------ snapshots

    def put_snapshot(self, snap, run_id: str | None = None) -> None:
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO snapshots VALUES (?,?,?,?,?)",
                            (snap.snapshot_id, run_id, snap.person_id, snap.model_dump_json(), now_utc().isoformat()))

    def snapshot(self, snapshot_id: str) -> dict | None:
        r = self.db.execute("SELECT body FROM snapshots WHERE snapshot_id=?", (snapshot_id,)).fetchone()
        return json.loads(r[0]) if r else None

    # ------------------------------------------------------------------ calls

    def log_call(self, run_id: str, req, res) -> int:
        text = req.text()
        u = res.usage or {}
        with self.db:
            cur = self.db.execute(
                "INSERT INTO calls (run_id, role, doctor_id, pass_no, model, prompt_version, prompt_hash, system, blocks, "
                "meta, response, tokens_in, tokens_out, cached_tokens, latency_ms, cache_hit, error, at, at_ns, "
                "reasoning) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, req.role, req.meta.get("doctor_id"), int(req.meta.get("pass_no", 0)), res.model,
                 req.prompt_version, sha(text)[:16], req.system, json.dumps(req.blocks),
                 json.dumps({k: v for k, v in req.meta.items() if k not in ("manifest_facts",)}, default=str),
                 res.raw if res.raw is not None else json.dumps(res.data), int(u.get("input_tokens", 0)),
                 int(u.get("output_tokens", 0)), int(u.get("cache_read_input_tokens", 0)), res.latency_ms,
                 int(res.cache_hit), res.error, now_utc().isoformat(), time.time_ns(),
                 getattr(res, "reasoning", None)))
        return int(cur.lastrowid)

    def calls(self, run_id: str | None = None) -> list[dict]:
        cols = ["call_id", "run_id", "role", "doctor_id", "pass_no", "model", "prompt_version", "prompt_hash", "system",
                "blocks", "meta", "response", "tokens_in", "tokens_out", "cached_tokens", "latency_ms", "cache_hit",
                "error", "at", "at_ns", "reasoning"]
        q = f"SELECT {', '.join(cols)} FROM calls" + (" WHERE run_id=?" if run_id else "") + " ORDER BY call_id"
        out = []
        for r in self.db.execute(q, (run_id,) if run_id else ()).fetchall():
            d = dict(zip(cols, r))
            d["blocks"] = json.loads(d["blocks"])
            d["meta"] = json.loads(d["meta"])
            out.append(d)
        return out

    # ------------------------------------------------------------------ plans

    def put_plan(self, run_id: str, pass_no: int, kind: str, body: Any) -> str:
        text = body if isinstance(body, str) else json.dumps(body, default=str, sort_keys=True)
        pid = f"{run_id}:{kind}:{pass_no}:{sha(text)[:10]}"
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO plans VALUES (?,?,?,?,?,?)",
                            (pid, run_id, pass_no, kind, text, now_utc().isoformat()))
        return pid

    def plan(self, plan_id: str) -> dict | None:
        r = self.db.execute("SELECT body FROM plans WHERE plan_id=?", (plan_id,)).fetchone()
        return json.loads(r[0]) if r else None

    def plans(self, run_id: str, kind: str | None = None) -> list[dict]:
        q = "SELECT plan_id, pass_no, kind, body FROM plans WHERE run_id=?" + (" AND kind=?" if kind else "")
        rows = self.db.execute(q + " ORDER BY rowid", (run_id, kind) if kind else (run_id,)).fetchall()
        return [{"plan_id": r[0], "pass_no": r[1], "kind": r[2], "body": json.loads(r[3])} for r in rows]

    # ------------------------------------------------------------------ alerts, reviews, markers

    def add_alert(self, rule_id: str, snapshot_id: str, person_id: str, body: str, at: datetime) -> bool:
        with self.db:
            cur = self.db.execute("INSERT OR IGNORE INTO alerts VALUES (?,?,?,?,?,?)",
                                  (rule_id, snapshot_id, person_id, body, at.isoformat(), time.time_ns()))
        return cur.rowcount == 1

    def alerts(self, person_id: str | None = None) -> list[dict]:
        rows = self.db.execute("SELECT rule_id, snapshot_id, person_id, body, at, at_ns FROM alerts ORDER BY at_ns").fetchall()
        out = [{"rule_id": r[0], "snapshot_id": r[1], "person_id": r[2], "body": json.loads(r[3]), "at": r[4],
                "at_ns": r[5]} for r in rows]
        return [a for a in out if person_id is None or a["person_id"] == person_id]

    def add_review(self, run_id: str, body: dict) -> int:
        with self.db:
            cur = self.db.execute("INSERT INTO reviews (run_id, body, at) VALUES (?,?,?)",
                                  (run_id, json.dumps(body, default=str), now_utc().isoformat()))
        return int(cur.lastrowid)

    def reviews(self, run_id: str | None = None) -> list[dict]:
        q = "SELECT review_id, run_id, body, at FROM reviews" + (" WHERE run_id=?" if run_id else "") + " ORDER BY review_id"
        return [{"review_id": r[0], "run_id": r[1], "body": json.loads(r[2]), "at": r[3]}
                for r in self.db.execute(q, (run_id,) if run_id else ()).fetchall()]

    def mark(self, run_id: str, name: str) -> None:
        with self.db:
            self.db.execute("INSERT INTO markers (run_id, name, at_ns) VALUES (?,?,?)", (run_id, name, time.time_ns()))

    def markers(self, run_id: str) -> dict[str, int]:
        return {r[0]: r[1] for r in self.db.execute("SELECT name, at_ns FROM markers WHERE run_id=? ORDER BY seq",
                                                    (run_id,)).fetchall()}

    # ------------------------------------------------------------------ trigger state

    def last_event_id(self) -> int:
        r = self.db.execute("SELECT last_event_id FROM trigger_state ORDER BY seq DESC LIMIT 1").fetchone()
        return int(r[0]) if r else 0

    def set_last_event_id(self, eid: int) -> None:
        with self.db:
            self.db.execute("INSERT INTO trigger_state (last_event_id, at) VALUES (?,?)", (eid, now_utc().isoformat()))
