"""Vocabulary registry (designdoc2 FB7): proposals for new action types and target aliases, mirroring Part 1's
schema registry (versioned, propose -> review -> activate). Insert-only: every status change is a new version row.
Active entries are merged into the dynamic enums on the next config load (load_config(vocab_registry=...))."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from accum.models import now_utc

_SCHEMA = """
CREATE TABLE IF NOT EXISTS vocab_versions (
    proposal_id INTEGER NOT NULL, version INTEGER NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL,
    status TEXT NOT NULL, body TEXT NOT NULL, actor TEXT, reason TEXT, at TEXT NOT NULL,
    PRIMARY KEY (proposal_id, version)
);
CREATE TRIGGER IF NOT EXISTS vv_no_update BEFORE UPDATE ON vocab_versions
BEGIN SELECT RAISE(ABORT, 'vocabulary versions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS vv_no_delete BEFORE DELETE ON vocab_versions
BEGIN SELECT RAISE(ABORT, 'vocabulary versions are immutable'); END;
"""
KINDS = ("action_type", "target_alias")


def normalize(value: str) -> str:
    return str(value).strip().lower().replace(" ", "_").replace("-", "_")


class VocabRegistry:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(_SCHEMA)

    def _latest(self) -> list[dict]:
        rows = self.db.execute(
            "SELECT proposal_id, version, kind, value, status, body, actor, reason, at FROM vocab_versions v "
            "WHERE version = (SELECT max(version) FROM vocab_versions w WHERE w.proposal_id = v.proposal_id) "
            "ORDER BY proposal_id").fetchall()
        out = []
        for r in rows:
            body = json.loads(r[5])
            out.append({"proposal_id": r[0], "version": r[1], "kind": r[2], "value": r[3], "status": r[4],
                        "family": body.get("family"), "aliases": body.get("aliases", []), "source": body.get("source"),
                        "proposal_reason": body.get("reason"), "actor": r[6], "reason": r[7], "at": r[8]})
        return out

    def _write(self, pid: int, version: int, kind: str, value: str, status: str, body: dict, actor: str | None,
               reason: str | None) -> None:
        with self.db:
            self.db.execute("INSERT INTO vocab_versions VALUES (?,?,?,?,?,?,?,?,?)",
                            (pid, version, kind, value, status, json.dumps(body, default=str), actor, reason,
                             now_utc().isoformat()))

    def propose(self, kind: str, value: str, family: str | None = None, aliases: list[str] | None = None, *,
                source: str = "", reason: str = "") -> int:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        v = normalize(value)
        for p in self._latest():
            if p["kind"] == kind and p["value"] == v and p["status"] in ("open", "active"):
                return p["proposal_id"]
        pid = int(self.db.execute("SELECT coalesce(max(proposal_id), 0) + 1 FROM vocab_versions").fetchone()[0])
        self._write(pid, 1, kind, v, "open", {"family": family, "aliases": aliases or [], "source": source,
                                              "reason": reason}, source or None, reason)
        return pid

    def _transition(self, pid: int, status: str, actor: str, reason: str | None) -> dict:
        cur = next((p for p in self._latest() if p["proposal_id"] == pid), None)
        if cur is None or cur["status"] != "open":
            raise ValueError(f"vocabulary proposal {pid} is not open")
        body = {"family": cur["family"], "aliases": cur["aliases"], "source": cur["source"],
                "reason": cur["proposal_reason"]}
        self._write(pid, cur["version"] + 1, cur["kind"], cur["value"], status, body, actor, reason)
        return {**cur, "status": status, "version": cur["version"] + 1}

    def approve(self, pid: int, reviewer: str) -> dict:
        return self._transition(pid, "active", reviewer, "approved")

    def reject(self, pid: int, reviewer: str, reason: str) -> dict:
        return self._transition(pid, "rejected", reviewer, reason)

    def active(self) -> list[dict]:
        return [p for p in self._latest() if p["status"] == "active"]

    def open(self) -> list[dict]:
        return [p for p in self._latest() if p["status"] == "open"]

    def all(self) -> list[dict]:
        return self._latest()

    def sync_queue(self, entries: list[dict]) -> list[int]:
        """Idempotent: each queue entry (kind, value, source, reason) becomes at most one open proposal."""
        return [self.propose(e["kind"], e["value"], e.get("family"), e.get("aliases"), source=e.get("source", ""),
                             reason=e.get("reason", "")) for e in entries]

    def propose_unknown_targets(self, actions: list[dict], cfg, source: str) -> list[int]:
        """FB7: clinician-added actions whose target has no alias and whose action type is unknown."""
        ids = []
        for a in actions:
            t = normalize(a.get("target", ""))
            if t and t not in cfg.alias_index:
                ids.append(self.propose("target_alias", t, source=source,
                                        reason=f"clinician-added action target '{t}' has no alias"))
            at = a.get("action_type")
            if at and at not in cfg.ACTION_TYPES:
                ids.append(self.propose("action_type", at, family=a.get("family"), source=source,
                                        reason=f"clinician-added action type '{at}' is not in the vocabulary"))
        return ids
