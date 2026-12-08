"""Card feedback (designdoc2 FB10): relevance statistics per card, and clinician-proposed cards written as YAML
with status: proposed (activated only by a reviewer moving them into config/cards/)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import yaml

from accum import config as p1config
from accum.models import now_utc

DEFAULT_PROPOSED_DIR = "exports/feedback/proposed_cards"


class CardFeedback:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS card_feedback (id INTEGER PRIMARY KEY AUTOINCREMENT, card_id TEXT NOT NULL,
            run_id TEXT, relevant INTEGER NOT NULL, note TEXT, at TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS cf_no_update BEFORE UPDATE ON card_feedback
        BEGIN SELECT RAISE(ABORT, 'card feedback is append-only'); END;
        """)

    def record(self, card_id: str, run_id: str | None, relevant: bool, note: str | None = None) -> None:
        with self.db:
            self.db.execute("INSERT INTO card_feedback (card_id, run_id, relevant, note, at) VALUES (?,?,?,?,?)",
                            (card_id, run_id, int(bool(relevant)), note, now_utc().isoformat()))

    def stats(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for cid, rel, n in self.db.execute(
                "SELECT card_id, relevant, count(*) FROM card_feedback GROUP BY card_id, relevant ORDER BY card_id"):
            d = out.setdefault(cid, {"relevant": 0, "irrelevant": 0})
            d["relevant" if rel else "irrelevant"] += n
        for d in out.values():
            total = d["relevant"] + d["irrelevant"]
            d["relevance_rate"] = d["relevant"] / total if total else None
        return out

    def notes(self, card_id: str) -> list[str]:
        return [r[0] for r in self.db.execute("SELECT note FROM card_feedback WHERE card_id=? AND note IS NOT NULL",
                                              (card_id,))]


def propose_card(card: dict, proposed_by: str, directory: str | Path | None = None) -> Path:
    for k in ("card_id", "domain", "text", "source"):
        if not card.get(k):
            raise ValueError(f"proposed card needs {k}")
    d = p1config.resolve_path(directory or DEFAULT_PROPOSED_DIR)
    d.mkdir(parents=True, exist_ok=True)
    body = {"version": 1, "type": "soft", "lenses": [], "applies_when": {"all": []}, "effect": "", "url": None,
            "evidence_grade": None, **card, "status": "proposed", "proposed_by": proposed_by,
            "proposed_at": now_utc().date().isoformat()}
    p = d / f"{card['card_id']}.yaml"
    p.write_text(yaml.safe_dump(body, sort_keys=False, allow_unicode=True))
    return p
