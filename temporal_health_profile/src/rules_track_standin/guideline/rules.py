"""Rule table loader (stand-in, ADR P2-001). Reads rule_table.csv and action_vocab.csv from a rules directory."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rules_track_standin.guideline import safe_expr

DEFAULT_RULES_DIR = Path(__file__).resolve().parents[1] / "rules"
REQUIRED = ["rule_id", "pathway", "trigger_expr", "action_text_doctor", "action_text_patient", "priority",
            "retest_days", "source", "section", "evidence_grade", "team_judgment", "action_types", "tests", "url"]


class RuleTableError(ValueError):
    pass


@dataclass(frozen=True)
class Rule:
    rule_id: str
    pathway: str
    trigger_expr: str
    action_text_doctor: str
    action_text_patient: str
    priority: str
    retest_days: int | None
    source: str
    section: str
    evidence_grade: str | None
    team_judgment: bool
    action_types: tuple[str, ...]
    tests: tuple[str, ...]
    citations: tuple[dict, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id, "pathway": self.pathway, "trigger_expr": self.trigger_expr,
            "action_text_doctor": self.action_text_doctor, "action_text_patient": self.action_text_patient,
            "priority": self.priority, "retest_days": self.retest_days, "source": self.source,
            "section": self.section, "evidence_grade": self.evidence_grade, "team_judgment": self.team_judgment,
            "action_types": list(self.action_types), "tests": list(self.tests),
            "citations": [dict(c) for c in self.citations],
        }


def _split(v: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in (v or "").split("|") if x.strip())


def load_vocab(rules_dir: Path) -> set[str]:
    with open(rules_dir / "action_vocab.csv", newline="") as f:
        return {r["action_type"].strip() for r in csv.DictReader(f) if r.get("action_type", "").strip()}


def load_rules(rules_dir: str | Path | None = None) -> list[Rule]:
    d = Path(rules_dir) if rules_dir else DEFAULT_RULES_DIR
    vocab = load_vocab(d)
    out: list[Rule] = []
    seen: set[str] = set()
    with open(d / "rule_table.csv", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
        if missing:
            raise RuleTableError(f"rule_table.csv is missing columns {missing}")
        for i, r in enumerate(reader, start=2):
            rid = r["rule_id"].strip()
            if not rid:
                raise RuleTableError(f"line {i}: empty rule_id")
            if rid in seen:
                raise RuleTableError(f"line {i}: duplicate rule_id {rid}")
            seen.add(rid)
            try:
                safe_expr.check(r["trigger_expr"])
            except safe_expr.UnsafeExpressionError as ex:
                raise RuleTableError(f"{rid}: trigger_expr rejected: {ex}") from None
            ats = _split(r["action_types"])
            unknown = [a for a in ats if a not in vocab]
            if unknown:
                raise RuleTableError(f"{rid}: action_types {unknown} not in action_vocab.csv")
            rd = r["retest_days"].strip()
            grade = r["evidence_grade"].strip() or None
            tj = r["team_judgment"].strip().lower()
            if tj not in ("true", "false"):
                raise RuleTableError(f"{rid}: team_judgment must be true or false")
            url = r["url"].strip() or None
            out.append(Rule(
                rule_id=rid, pathway=r["pathway"].strip(), trigger_expr=r["trigger_expr"].strip(),
                action_text_doctor=r["action_text_doctor"], action_text_patient=r["action_text_patient"],
                priority=r["priority"].strip(), retest_days=int(rd) if rd else None, source=r["source"].strip(),
                section=r["section"].strip(), evidence_grade=grade, team_judgment=tj == "true",
                action_types=ats, tests=_split(r["tests"]),
                citations=({"source": r["source"].strip(), "section": r["section"].strip(),
                            "evidence_grade": grade, "url": url},),
            ))
    return out
