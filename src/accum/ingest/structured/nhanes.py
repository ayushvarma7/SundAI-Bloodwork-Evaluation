"""Deterministic NHANES 2017-March 2020 ingestion (Phase 5). No LLM anywhere on this path."""
from __future__ import annotations

import csv
import json
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import yaml

from accum import units
from accum.factory import build_fact
from accum.models import Fact, FactKind, LabelRole, RawDocument, TimePrecision
from accum.timeparse import _add_months

MAPPING_PATH = Path(__file__).parent / "mappings" / "nhanes_2017_2020.yaml"
EXTRACTOR = "nhanes_mapper@1"
YES_NO = {"1": "present", "2": "absent", "7": "unknown", "9": "unknown"}
YES_NO_BORDERLINE = {"1": "present", "2": "absent", "3": "possible", "7": "unknown", "9": "unknown"}
ANSWER_WORD = {"1": "yes", "2": "no", "3": "borderline", "7": "refused", "9": "dont_know"}


def load_mapping(path: Path = MAPPING_PATH) -> dict[str, Any]:
    return yaml.safe_load(path.read_text())


def _blank(v: str | None) -> bool:
    return v is None or str(v).strip() == ""


def _code(v: str) -> str:
    """'2.0' -> '2' (pandas wrote integer codes as floats)."""
    try:
        f = float(v)
        return str(int(f)) if f == int(f) else str(f)
    except ValueError:
        return v.strip()


@dataclass
class RowExtraction:
    facts: list[Fact] = field(default_factory=list)
    survey_meta: dict[str, str] = field(default_factory=dict)


class NhanesMapper:
    def __init__(self, mapping: dict[str, Any] | None = None):
        self.mapping = mapping or load_mapping()
        self.cols = {c["column"]: c for c in self.mapping["columns"]}
        self.cycle_start = datetime.fromisoformat(self.mapping["cycle"]["start"]).replace(tzinfo=timezone.utc)
        cycle_end = datetime.fromisoformat(self.mapping["cycle"]["end"]).replace(tzinfo=timezone.utc)
        self.cycle_end = cycle_end + timedelta(days=1)  # exclusive end: through 2020-03-31
        self.source = self.mapping["source"]
        self.licence = self.mapping["licence"]

    # ------------------------------------------------------------------ documents

    def patient_id(self, row: dict[str, str]) -> str:
        spec = self.mapping["patient_id"]
        return spec["format"].format(_code(row[spec["column"]]))

    @staticmethod
    def row_content(row: dict[str, str], header: list[str]) -> str:
        """The raw document: the original CSV row as an ordered JSON object (values exactly as in the file)."""
        return json.dumps({h: row.get(h, "") for h in header}, ensure_ascii=False)

    def put_row(self, rawstore, row: dict[str, str], header: list[str], received_at: datetime | None = None):
        return rawstore.put(
            self.row_content(row, header),
            patient_id=self.patient_id(row),
            doc_type="lab_panel_row",
            authored_at=None,
            authored_precision=TimePrecision.CYCLE,
            source=self.source,
            synthetic=False,
            licence=self.licence,
            received_at=received_at,
        )

    # ------------------------------------------------------------------ windows

    def window(self, spec: dict[str, Any]) -> tuple[datetime | None, datetime | None]:
        w = spec.get("window")
        if w == "ever":
            return None, self.cycle_end
        if w == "past_12_months":
            return _add_months(self.cycle_start, -12), self.cycle_end
        if w == "past_30_days":
            return self.cycle_start - timedelta(days=30), self.cycle_end
        return self.cycle_start, self.cycle_end

    # ------------------------------------------------------------------ extraction

    def extract(self, doc: RawDocument, content: str, *, registry, run_id: str, recorded_at: datetime) -> RowExtraction:
        row: dict[str, str] = json.loads(content)
        pid = doc.patient_id
        out = RowExtraction()
        schema_version = registry.version
        row_attrs: dict[str, Any] = {"cycle": "2017-2020", "source_dataset": self.source}
        for col, spec in self.cols.items():
            if spec.get("role") == "row_attribute" and not _blank(row.get(col)):
                row_attrs[spec["attribute"]] = spec.get("codes", {}).get(_code(row[col]), row[col])

        # attribute_of columns collected per target column
        extra: dict[str, dict[str, Any]] = {}
        for col, spec in self.cols.items():
            if spec.get("role") == "attribute_of" and not _blank(row.get(col)):
                v: Any = row[col]
                if "codes" in spec:
                    v = spec["codes"].get(_code(v), v)
                else:
                    v = float(v)
                extra.setdefault(spec["of"], {})[spec["attribute"]] = v

        duals = {spec["dual_of"]: col for col, spec in self.cols.items() if spec.get("dual_of")}

        def common(spec, concept_id, kind, label_role, **kw) -> Fact:
            c = registry.get(concept_id)
            return build_fact(
                patient_id=pid, concept_id=concept_id, kind=kind, label_role=label_role, schema_version=schema_version,
                valid_precision=TimePrecision.CYCLE, recorded_at=recorded_at, doc_id=doc.doc_id, extractor=EXTRACTOR,
                run_id=run_id, **kw,
            )

        for col, spec in self.cols.items():
            role = spec.get("role")
            if spec.get("ignore") or role in ("patient_id", "row_attribute", "attribute_of"):
                continue
            raw = row.get(col)
            if role == "survey_meta":
                if not _blank(raw):
                    out.survey_meta[col] = raw
                continue
            if spec.get("dual_of"):
                # Produces a fact only when the conventional column is missing (one fact per concept: N4).
                if not _blank(row.get(spec["dual_of"])) or _blank(raw):
                    continue
            if _blank(raw):
                continue  # missing -> no fact (never 0, never absent: N3)
            concept_id, kind = spec["concept_id"], FactKind(spec["kind"])
            label_role = LabelRole(spec["label_role"])
            attrs = {**row_attrs, **spec.get("attributes", {}), "source_column": col}
            if col in duals and not _blank(row.get(duals[col])):
                attrs["si_column"] = duals[col]
                attrs["si_value"] = row[duals[col]]
            attrs.update(extra.get(col, {}))

            if kind == FactKind.MEASUREMENT:
                c = registry.get(concept_id)
                n = units.normalize(concept_id, raw, spec.get("unit"), c.canonical_unit if c else None)
                out.facts.append(common(
                    spec, concept_id, kind, label_role, assertion="present", value=n.value, unit=n.unit,
                    original_value=n.original_value, original_unit=n.original_unit, valid_from=self.cycle_start,
                    valid_to=self.cycle_end, flags=n.flags, attributes=attrs,
                ))
            elif kind == FactKind.DEMOGRAPHIC:
                code = _code(raw)
                if "codes" in spec:
                    value: Any = spec["codes"].get(code)
                    if value is None:
                        continue
                    unit = None
                else:
                    value, unit = float(raw), spec.get("unit")
                    if spec.get("topcode") is not None and value >= spec["topcode"]:
                        attrs["topcoded"] = True
                out.facts.append(common(
                    spec, concept_id, kind, label_role, assertion="present", value=value, unit=unit,
                    original_value=raw, original_unit=spec.get("unit"), valid_from=self.cycle_start,
                    valid_to=self.cycle_end, attributes=attrs,
                ))
            elif kind == FactKind.REPORTED:
                code = _code(raw)
                table = YES_NO_BORDERLINE if spec.get("answer") == "yes_no_borderline" else YES_NO
                if code not in table:
                    continue
                attrs["answer"] = ANSWER_WORD.get(code, code)
                attrs["window"] = spec.get("window")
                vf, vt = self.window(spec)
                out.facts.append(common(
                    spec, concept_id, kind, label_role, assertion=table[code], value=None, original_value=raw,
                    valid_from=vf, valid_to=vt, attributes=attrs,
                ))
            elif kind == FactKind.STATE and spec.get("format") == "rx_json_list":
                for item in json.loads(raw):
                    a = {**attrs, "drug_id": item.get("drug_id"), "days_taken": item.get("days"),
                         "icd10_reason": item.get("icd10", []), "icd10_reason_desc": item.get("icd10_desc", []),
                         "explicit_valid_to": self.cycle_end.isoformat(), "observed_window": True}
                    out.facts.append(common(
                        spec, concept_id, kind, label_role, assertion="present", value={"name": item["drug"]},
                        original_value=item["drug"], valid_from=self.cycle_start, valid_to=self.cycle_end,
                        attributes=a,
                    ))
        return out

    # ------------------------------------------------------------------ round trip (test N2)

    def rebuild_row(self, facts: list[Fact]) -> dict[str, Any]:
        """Reconstruct the mapped CSV values of one row from its facts."""
        out: dict[str, Any] = {}
        by_col: dict[str, list[Fact]] = {}
        for f in facts:
            by_col.setdefault(f.attributes.get("source_column", ""), []).append(f)
        for col, spec in self.cols.items():
            if spec.get("ignore") or spec.get("role") in ("patient_id", "row_attribute", "survey_meta"):
                continue
            if spec.get("role") == "attribute_of":
                for f in by_col.get(spec["of"], []):
                    if spec["attribute"] in f.attributes:
                        v = f.attributes[spec["attribute"]]
                        if "codes" in spec:
                            inv = {val: k for k, val in spec["codes"].items()}
                            v = inv.get(v, v)
                        out[col] = v
                continue
            if spec.get("dual_of"):
                prim = by_col.get(spec["dual_of"], []) or by_col.get(col, [])
                if prim and prim[0].value is not None and prim[0].unit:
                    out[col] = units.convert(spec["concept_id"], prim[0].value, prim[0].unit, spec["unit"])
                continue
            fs = by_col.get(col, [])
            if not fs:
                continue
            f = fs[0]
            kind = FactKind(spec["kind"])
            if kind == FactKind.MEASUREMENT:
                out[col] = units.convert(spec["concept_id"], f.value, f.unit, spec["unit"]) if f.unit else f.value
            elif kind == FactKind.DEMOGRAPHIC:
                if "codes" in spec:
                    inv = {v: k for k, v in spec["codes"].items()}
                    out[col] = inv.get(f.value)
                else:
                    out[col] = f.value
            elif kind == FactKind.REPORTED:
                inv = {v: k for k, v in ANSWER_WORD.items()}
                out[col] = inv.get(f.attributes.get("answer"))
            elif kind == FactKind.STATE:
                out[col] = sorted({x.value["name"] for x in fs})
        return out


def read_csv(path: str | Path) -> tuple[list[str], list[dict[str, str]]]:
    with open(path, newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return list(reader.fieldnames or []), rows


def sample_rows(rows: list[dict[str, str]], n: int, seed: int = 42,
                strata: list[str] | None = None) -> list[dict[str, str]]:
    """Seeded sample. With strata, rows with extreme values / missingness are guaranteed coverage first."""
    rng = random.Random(seed)
    picked: list[dict[str, str]] = []
    seen: set[str] = set()
    for col in strata or []:
        vals = [(float(r[col]), i) for i, r in enumerate(rows) if not _blank(r.get(col))]
        if not vals:
            continue
        vals.sort()
        missing = [i for i, r in enumerate(rows) if _blank(r.get(col))]
        for i in (vals[0][1], vals[-1][1], *(rng.sample(missing, 1) if missing else [])):
            if rows[i]["SEQN"] not in seen and len(picked) < n:
                seen.add(rows[i]["SEQN"])
                picked.append(rows[i])
    rest = [r for r in rows if r["SEQN"] not in seen]
    picked += rng.sample(rest, n - len(picked))
    return sorted(picked, key=lambda r: float(r["SEQN"]))


def iter_csv(path: str | Path) -> Iterable[dict[str, str]]:
    with open(path, newline="") as fh:
        yield from csv.DictReader(fh)
