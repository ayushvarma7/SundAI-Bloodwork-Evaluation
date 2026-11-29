"""Label firewall and eval store (section 7).

In evaluation runs a mask withholds outcome-like facts (advice received, prescriptions, diagnosis answers)
from the patient graph so a model cannot read the answer it is tested on. Withheld facts and survey design
variables live in the eval store, never in the graph.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from accum.models import Fact, LabelRole, RawDocument


class Mask(BaseModel):
    name: str
    applies_to_sources: list[str] = Field(default_factory=list)
    withhold_label_roles: list[LabelRole] = Field(default_factory=list)
    withhold_concepts: list[str] = Field(default_factory=list)

    def withholds(self, fact: Fact, doc: RawDocument | None) -> bool:
        if self.applies_to_sources and (doc is None or doc.source not in self.applies_to_sources):
            return False
        return fact.label_role in self.withhold_label_roles or fact.concept_id in self.withhold_concepts


def load_masks(path: str | Path, mapping: dict[str, Any] | None = None) -> dict[str, Mask]:
    data = yaml.safe_load(Path(path).read_text())
    fill = (mapping or {}).get("firewall_concepts", {})
    out = {}
    for name, m in data["masks"].items():
        m = dict(m)
        if not m.get("withhold_concepts"):
            m["withhold_concepts"] = list(fill.get(name, []))
        out[name] = Mask(name=name, **m)
    return out


class EvalStore:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS survey_meta (
                patient_id TEXT NOT NULL, variable TEXT NOT NULL, value TEXT, source TEXT NOT NULL,
                PRIMARY KEY (patient_id, variable, source)
            );
            CREATE TABLE IF NOT EXISTS withheld_facts (
                mask TEXT NOT NULL, patient_id TEXT NOT NULL, fact_id TEXT NOT NULL, label_role TEXT NOT NULL,
                concept_id TEXT NOT NULL, fact_json TEXT NOT NULL, PRIMARY KEY (mask, fact_id)
            );
            CREATE TABLE IF NOT EXISTS dataset_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """
        )

    def put_survey_meta(self, patient_id: str, values: dict[str, str], source: str) -> None:
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO survey_meta VALUES (?,?,?,?)",
                [(patient_id, k, v, source) for k, v in values.items()],
            )

    def survey_meta_patients(self, source: str | None = None) -> set[str]:
        q = "SELECT DISTINCT patient_id FROM survey_meta" + (" WHERE source = ?" if source else "")
        return {r[0] for r in self.db.execute(q, (source,) if source else ())}

    def put_withheld(self, mask: str, facts: list[Fact]) -> None:
        with self.db:
            self.db.executemany(
                "INSERT OR IGNORE INTO withheld_facts VALUES (?,?,?,?,?,?)",
                [(mask, f.patient_id, f.fact_id, f.label_role.value, f.concept_id, f.model_dump_json()) for f in facts],
            )

    def withheld(self, mask: str | None = None, patient_id: str | None = None) -> list[Fact]:
        q, args = "SELECT fact_json FROM withheld_facts WHERE 1=1", []
        if mask:
            q += " AND mask = ?"
            args.append(mask)
        if patient_id:
            q += " AND patient_id = ?"
            args.append(patient_id)
        return [Fact.model_validate_json(r[0]) for r in self.db.execute(q, args)]

    def withheld_count(self, mask: str | None = None) -> int:
        if mask:
            return self.db.execute("SELECT count(*) FROM withheld_facts WHERE mask=?", (mask,)).fetchone()[0]
        return self.db.execute("SELECT count(*) FROM withheld_facts").fetchone()[0]

    def set_meta(self, key: str, value: Any) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO dataset_meta VALUES (?,?)", (key, json.dumps(value, default=str)))

    def get_meta(self, key: str) -> Any:
        r = self.db.execute("SELECT value FROM dataset_meta WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else None


class Firewall:
    def __init__(self, evalstore: EvalStore, mask: Mask | None = None):
        self.evalstore = evalstore
        self.mask = mask

    def split(self, facts: list[Fact], doc: RawDocument | None) -> tuple[list[Fact], list[Fact]]:
        allowed, withheld = [], []
        for f in facts:
            if f.label_role == LabelRole.SURVEY_META:
                withheld.append(f)  # never enters the graph, mask or not
            elif self.mask is not None and self.mask.withholds(f, doc):
                withheld.append(f)
            else:
                allowed.append(f)
        if withheld:
            self.evalstore.put_withheld(self.mask.name if self.mask else "survey_meta", withheld)
        return allowed, withheld
