"""Load the rule table and companion CSVs from rules/. Nothing clinical is hard-coded here."""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .safe_expr import compile_expr

REPO = Path(__file__).resolve().parents[2]
RULES_DIR = Path(os.environ.get("RULES_DIR", REPO / "rules"))

PRIORITIES = ("urgent", "high", "moderate", "routine")
SOURCE_URLS = {
    "ADA": "https://diabetesjournals.org/care/issue/49/Supplement_1",
    "USPSTF": "https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/screening-for-prediabetes-and-type-2-diabetes",
    "KDIGO": "https://kdigo.org/guidelines/diabetes-ckd/",
    "AHA/ACC": "https://doi.org/10.1161/CIR.0000000000000625",
    "Alberti": "https://doi.org/10.1161/CIRCULATIONAHA.109.192644",
}


@dataclass(frozen=True)
class Rule:
    rule_id: str
    pathway: str
    trigger_expr: str
    action_text_doctor: str
    action_text_patient: str
    priority: str
    retest_days: int
    source: str
    section: str
    evidence_grade: str | None
    team_judgment: bool
    action_types: tuple[str, ...]
    tests: tuple[str, ...]

    @property
    def merge_key(self) -> tuple[str, str]:
        test = next((t for t in self.tests if t != "*"), "")
        return (self.action_types[0] if self.action_types else self.rule_id, test)

    def citations(self) -> list[dict]:
        out = []
        for src in [s.strip() for s in self.source.split(";")]:
            url = next((u for k, u in SOURCE_URLS.items() if k in src), None)
            out.append({"source": src, "section": self.section, "evidence_grade": self.evidence_grade, "url": url})
        return out

    def to_dict(self) -> dict:
        d = {k: getattr(self, k) for k in self.__dataclass_fields__}
        d["action_types"], d["tests"] = list(self.action_types), list(self.tests)
        d["citations"] = self.citations()
        return d


def _split(s: str | None) -> tuple[str, ...]:
    return tuple(x.strip() for x in (s or "").split("|") if x.strip())


@lru_cache(maxsize=1)
def load_rules() -> tuple[Rule, ...]:
    vocab = {r["rule_id"]: r for r in csv.DictReader(open(RULES_DIR / "action_vocab.csv", newline=""))}
    rules = []
    seen = set()
    for row in csv.DictReader(open(RULES_DIR / "rule_table.csv", newline="", encoding="utf-8")):
        rid = row["rule_id"].strip()
        if rid in seen:
            raise ValueError(f"duplicate rule_id {rid}")
        seen.add(rid)
        if row["priority"] not in PRIORITIES:
            raise ValueError(f"{rid}: bad priority {row['priority']!r}")
        if row["pathway"] not in ("A", "B", "any"):
            raise ValueError(f"{rid}: bad pathway {row['pathway']!r}")
        if not row["source"].strip() or not row["section"].strip():
            raise ValueError(f"{rid}: every rule needs a source and section")
        compile_expr(row["trigger_expr"])  # fail fast on bad syntax
        v = vocab.get(rid, {})
        rules.append(Rule(
            rule_id=rid,
            pathway=row["pathway"],
            trigger_expr=row["trigger_expr"].strip(),
            action_text_doctor=row["action_text_doctor"].strip(),
            action_text_patient=row["action_text_patient"].strip(),
            priority=row["priority"],
            retest_days=int(row["retest_days"]),
            source=row["source"].strip(),
            section=row["section"].strip(),
            evidence_grade=row["evidence_grade"].strip() or None,
            team_judgment=row["team_judgment"].strip().lower() == "true",
            action_types=_split(v.get("action_types")),
            tests=_split(v.get("tests")),
        ))
    return tuple(rules)


def get_rule(rule_id: str) -> Rule | None:
    return next((r for r in load_rules() if r.rule_id == rule_id), None)


@lru_cache(maxsize=1)
def load_screening_criteria() -> tuple[dict, ...]:
    rows = list(csv.DictReader(open(RULES_DIR / "screening_criteria.csv", newline="")))
    for r in rows:
        compile_expr(r["expr"])
    return tuple(rows)
