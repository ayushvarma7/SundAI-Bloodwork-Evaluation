"""Turn ANY JSON from the data team into PatientCase objects (contracts/README.md)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import date
from typing import Any

from pydantic import ValidationError

from .. import storage
from ..config import settings
from ..models import ExpectedAction, Lab, Patient, PatientCase
from .aliases import (CASE_ALIASES, LAB_ALIASES, LAB_CONTAINERS, LAB_SHORT, PATIENT_ALIASES,
                      RECORD_LISTS, norm)

log = logging.getLogger("ingest")


# ---------- storage helpers ----------

def case_path(case_id: str):
    return storage.path("cases", f"{case_id}.json")


# In-memory cache of every stored case: listing ~10k cases must not re-read 10k files.
_CACHE: dict[str, PatientCase] | None = None


def _cache() -> dict[str, PatientCase]:
    global _CACHE
    if _CACHE is None:
        _CACHE = {d["case_id"]: PatientCase(**d) for d in storage.list_json(settings.storage_dir / "cases")}
    return _CACHE


def save_case(case: PatientCase, raw: dict | None = None) -> None:
    storage.write_json(case_path(case.case_id), case)
    if raw is not None:
        storage.write_json(storage.path("raw", f"{case.case_id}.json"), raw)
    _cache()[case.case_id] = case


def case_exists(case_id: str) -> bool:
    return case_id in _cache()


def load_case(case_id: str) -> PatientCase | None:
    return _cache().get(case_id)


def all_cases() -> list[PatientCase]:
    return sorted(_cache().values(), key=lambda c: c.created_at, reverse=True)


# ---------- value helpers ----------

def to_float(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.fullmatch(r"\s*([-+]?\d+(?:\.\d+)?)\s*[a-zA-Z%/µ.0-9]*\s*", v)
        return float(m.group(1)) if m else None
    return None


def to_bool(v: Any) -> bool | None:
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in {"1", "1.0", "true", "yes", "y"}:
        return True
    if s in {"0", "0.0", "2", "2.0", "false", "no", "n", "3", "3.0"}:
        return False
    return None


def map_sex(v: Any) -> str:
    s = str(v).strip().lower()
    if s in {"1", "1.0", "m", "male", "man"}:
        return "M"
    if s in {"2", "2.0", "f", "female", "woman"}:
        return "F"
    return "unknown"


def map_smoker(v: Any) -> str:
    s = str(v).strip().lower()
    for k in ("never", "former", "current"):
        if k in s:
            return k
    if s in {"yes", "true", "1"}:
        return "current"
    if s in {"no", "false", "0"}:
        return "never"
    return "unknown"


def map_race(v: Any) -> str | None:
    s = str(v).strip().lower()
    nhanes = {"1": "mexican_american", "2": "other_hispanic", "3": "nh_white", "4": "nh_black",
              "6": "nh_asian", "7": "other"}
    return nhanes.get(s.replace(".0", ""), s or None)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")


def id_slug(text: str) -> str:
    """Case ids keep hyphens (e.g. demo-a, nhanes-93711)."""
    return re.sub(r"[^a-z0-9-]+", "_", str(text).lower()).strip("_-")


def egfr_ckd_epi_2021(scr: float, age: float, sex: str) -> float:
    k, a = (0.7, -0.241) if sex == "F" else (0.9, -0.302)
    v = 142 * min(scr / k, 1) ** a * max(scr / k, 1) ** -1.200 * 0.9938 ** age
    return round(v * (1.012 if sex == "F" else 1), 1)


# ---------- record extraction ----------

def find_records(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in RECORD_LISTS:
            if isinstance(payload.get(key), list):
                return payload[key]
        return [payload]
    return []


def flatten(d: dict, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        key = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict) and norm(k) not in LAB_CONTAINERS:
            out.update(flatten(v, key))
        else:
            out[key] = v
    return out


def labs_from_container(container: Any) -> list[tuple[str, Any, str | None]]:
    """Return (raw_name, value, unit) triples from a list-of-dicts or dict container."""
    items: list[tuple[str, Any, str | None]] = []
    if isinstance(container, list):
        for it in container:
            if not isinstance(it, dict):
                continue
            name = next((it[k] for k in ("name", "biomarker", "test", "analyte", "code") if k in it), None)
            value = next((it[k] for k in ("value", "result", "val") if k in it), None)
            unit = next((it[k] for k in ("unit", "units") if k in it), None)
            if name is not None:
                items.append((str(name), value, unit))
    elif isinstance(container, dict):
        for name, v in container.items():
            if isinstance(v, dict):
                items.append((str(name), v.get("value", v.get("result")), v.get("unit", v.get("units"))))
            else:
                items.append((str(name), v, None))
    return items


class _Builder:
    def __init__(self, idx: int, warnings: list[str]):
        self.idx, self.warnings = idx, warnings
        self.fields: dict[str, Any] = {}
        self.patient: dict[str, Any] = {}
        self.bp: dict[str, list[float]] = {"sbp": [], "dbp": []}
        self.labs: dict[str, Lab] = {}
        self.extra: dict[str, Any] = {}

    def warn(self, msg: str) -> None:
        self.warnings.append(f"Record {self.idx}: {msg}")

    def add_lab(self, raw_name: str, value: Any, unit: Any, allow_unknown: bool) -> bool:
        v = to_float(value)
        if v is None:
            return False
        known = LAB_ALIASES.get(norm(raw_name))
        if known is None and not allow_unknown:
            return False
        name, default_unit = known if known else (slug(raw_name), None)
        if name in self.labs:
            self.warn(f"duplicate lab '{name}' from '{raw_name}' ignored")
            return True
        self.labs[name] = Lab(name=name, value=v, unit=str(unit) if unit else default_unit, raw_name=raw_name)
        return True

    def set_patient(self, field: str, value: Any) -> None:
        if value is None or value == "":
            return
        if field in ("sbp", "dbp"):
            v = to_float(value)
            if v is not None:
                self.bp[field].append(v)
        elif field in ("age", "bmi", "waist_cm"):
            v = to_float(value)
            if v is not None:
                self.patient[field] = v
        elif field == "sex":
            self.patient["sex"] = map_sex(value)
        elif field == "smoker":
            self.patient["smoker"] = map_smoker(value)
        elif field == "race_ethnicity":
            self.patient["race_ethnicity"] = map_race(value)
        elif field in ("has_diabetes", "pregnant"):
            self.patient[field] = to_bool(value)
        elif field == "medications":
            meds = value if isinstance(value, list) else re.split(r"[;,]", str(value))
            self.patient["medications"] = [str(m).strip() for m in meds if str(m).strip()]

    def consume(self, record: dict) -> None:
        for key, value in record.items():
            if norm(key) in LAB_CONTAINERS:
                for raw, v, unit in labs_from_container(value):
                    self.add_lab(raw, v, unit, allow_unknown=True)
        rest = {k: v for k, v in record.items() if norm(k) not in LAB_CONTAINERS}
        for key, value in flatten(rest).items():
            last = norm(key.split(".")[-1])
            if last in CASE_ALIASES and CASE_ALIASES[last] not in self.fields:
                self.fields[CASE_ALIASES[last]] = value
            elif last in PATIENT_ALIASES:
                self.set_patient(PATIENT_ALIASES[last], value)
            elif last in LAB_ALIASES and self.add_lab(key.split(".")[-1], value, None, allow_unknown=False):
                pass
            else:
                self.extra[key] = value

    def fix_units(self) -> None:
        for name in ("fasting_glucose", "random_glucose"):
            lab = self.labs.get(name)
            if lab and ((lab.unit and "mmol" in lab.unit.lower()) or lab.value < 35):
                lab.value, lab.unit = round(lab.value * 18.016, 1), "mg/dL"
                self.warn(f"{name} converted from mmol/L to mg/dL")
        a1c = self.labs.get("hba1c")
        if a1c and (a1c.value > 20 or (a1c.unit and "mmol" in a1c.unit.lower())):
            a1c.value, a1c.unit = round(a1c.value * 0.0915 + 2.15, 1), "%"
            self.warn("hba1c converted from mmol/mol to %")

    def add_egfr(self, p: Patient) -> None:
        scr = self.labs.get("creatinine")
        if "egfr" in self.labs or not scr or p.age is None or p.sex not in ("M", "F"):
            return
        self.labs["egfr"] = Lab(name="egfr", value=egfr_ckd_epi_2021(scr.value, p.age, p.sex),
                                unit="mL/min/1.73m2", raw_name="computed:ckd-epi-2021")


def _label(fields: dict, p: Patient, labs: list[Lab], case_id: str) -> str:
    if isinstance(fields.get("label"), str) and fields["label"].strip():
        return fields["label"].strip()
    head = ""
    if p.age is not None:
        head = f"{p.age:g}{p.sex if p.sex != 'unknown' else ''}"
    parts = [f"{LAB_SHORT.get(l.name, l.name)} {l.value:g}" for l in labs[:2]]
    text = ", ".join([x for x in [head, *parts] if x])
    return text or case_id


def _parse_date(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _unique_id(base: str, taken: set[str]) -> str:
    cid, n = base, 1
    while case_exists(cid) or cid in taken:
        n += 1
        cid = f"{base}-{n}"
    return cid


async def _llm_map(record: dict, b: _Builder) -> None:
    """Fallback: let the model map an unrecognisable record."""
    from ..llm import LLMError, call_structured
    from ..llm_schemas import MappedCase
    try:
        mapped, _ = await call_structured(
            system=(settings.prompts_dir / "case_mapper.md").read_text(),
            context="<record>\n" + json.dumps(record, default=str)[:20000] + "\n</record>",
            instruction="Map this record now.",
            schema=MappedCase,
        )
    except LLMError as e:
        b.warn(f"LLM mapping failed: {e}")
        return
    for f in ("age", "sex", "bmi", "sbp", "dbp", "smoker", "has_diabetes", "medications"):
        val = getattr(mapped, f)
        if val is not None and val != "unknown" and val != []:
            b.set_patient(f, val)
    for lab in mapped.labs:
        b.add_lab(lab.raw_name, lab.value, lab.unit, allow_unknown=True)
    if b.labs:
        b.warn("mapped by LLM")


async def ingest_any(payload: Any, save: bool = True,
                     replace_existing: bool = False) -> tuple[list[PatientCase], list[str]]:
    """replace_existing=True keeps the record's own case_id and overwrites a stored case (dataset re-import)."""
    warnings: list[str] = []
    cases: list[PatientCase] = []
    taken: set[str] = set()
    for i, record in enumerate(find_records(payload)):
        if not isinstance(record, dict):
            warnings.append(f"Record {i} skipped: not an object")
            continue
        b = _Builder(i, warnings)
        b.consume(record)
        if not b.labs and not settings.mock_llm:
            await _llm_map(record, b)
        if not b.labs:
            b.warn("skipped: no lab values found")
            continue
        b.fix_units()
        for f in ("sbp", "dbp"):
            if b.bp[f]:
                b.patient[f] = round(sum(b.bp[f]) / len(b.bp[f]), 1)
        patient = Patient(**b.patient)
        b.add_egfr(patient)

        raw_id = b.fields.get("case_id")
        seqn = next((record[k] for k in record if norm(k) == "seqn"), None)
        if seqn is not None:
            seqn_txt = str(int(to_float(seqn))) if to_float(seqn) is not None else id_slug(seqn)
            base, source = f"nhanes-{seqn_txt}", f"nhanes:{seqn_txt}"
        elif raw_id is not None:
            base, source = id_slug(raw_id) or "case", "upload"
        else:
            digest = hashlib.sha1(json.dumps(record, sort_keys=True, default=str).encode()).hexdigest()
            base, source = f"case-{digest[:8]}", "upload"
        if isinstance(record.get("source"), str) and record["source"].strip():
            source = record["source"].strip()
        case_id = base if replace_existing and base not in taken else _unique_id(base, taken)
        taken.add(case_id)

        expected = None
        if b.fields.get("expected_actions") is not None:
            try:
                expected = [ExpectedAction(**a) for a in b.fields["expected_actions"]]
            except (ValidationError, TypeError):
                b.warn("expected_actions present but invalid; ignored")
        panel_date = _parse_date(b.fields.get("panel_date"))
        if panel_date is None:
            b.warn("no panel_date; due dates use today")
        for k in b.extra:
            b.warn(f"'{k}' not recognised, stored in extra")

        labs = list(b.labs.values())
        notes = b.fields.get("notes")
        case = PatientCase(
            case_id=case_id, label=_label(b.fields, patient, labs, case_id), source=source,
            panel_date=panel_date, patient=patient, labs=labs,
            notes=str(notes) if notes else None, expected_actions=expected, extra=b.extra,
        )
        cases.append(case)
        if save:
            save_case(case, record)
    return cases, warnings


def ingest_sync(payload: Any) -> tuple[list[PatientCase], list[str]]:
    return asyncio.run(ingest_any(payload))
