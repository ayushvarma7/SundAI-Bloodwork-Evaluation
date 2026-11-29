"""Deterministic unit normalization (Phase 4). The original value and unit are always kept by the caller."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

# Unit spellings -> UCUM code.
_ALIASES = {
    "mg/dl": "mg/dL", "mg / dl": "mg/dL", "mg%": "mg/dL",
    "mmol/l": "mmol/L", "mmol / l": "mmol/L", "mm": "mmol/L",
    "umol/l": "umol/L", "µmol/l": "umol/L", "μmol/l": "umol/L", "micromol/l": "umol/L",
    "%": "%", "percent": "%", "% hba1c": "%", "ngsp %": "%", "% (ngsp)": "%",
    "mmol/mol": "mmol/mol",
    "g/dl": "g/dL", "g/l": "g/L",
    "10*3/ul": "10*3/uL", "10^3/ul": "10*3/uL", "x10^3/ul": "10*3/uL", "k/ul": "10*3/uL", "1000/ul": "10*3/uL",
    "1000 cells/ul": "10*3/uL", "thou/ul": "10*3/uL", "10*9/l": "10*9/L", "10^9/l": "10*9/L", "x10^9/l": "10*9/L",
    "u/l": "U/L", "iu/l": "U/L", "units/l": "U/L",
    "mg/l": "mg/L", "ng/ml": "ng/mL", "nmol/l": "nmol/L",
    "ms": "ms", "msec": "ms", "milliseconds": "ms",
    "bpm": "/min", "/min": "/min", "beats/min": "/min",
    "years": "a", "year": "a", "yrs": "a", "y": "a", "a": "a",
    "{score}": "{score}", "score": "{score}", "points": "{score}",
    "kg": "kg", "cm": "cm", "mmhg": "mm[Hg]", "mm[hg]": "mm[Hg]",
    "ug/l": "ug/L", "µg/l": "ug/L", "μg/l": "ug/L",
    "ml/min/1.73m2": "mL/min/{1.73_m2}", "ml/min/1.73 m2": "mL/min/{1.73_m2}", "ml/min/{1.73_m2}": "mL/min/{1.73_m2}",
    "mg/g": "mg/g", "mg/mmol": "mg/mmol", "kg/m2": "kg/m2", "kg/m^2": "kg/m2",
    "h": "h", "hours": "h", "hr": "h", "km": "km", "min": "min", "minutes": "min",
}


def ucum(unit: str | None) -> str | None:
    if unit is None:
        return None
    u = unit.strip()
    if not u:
        return None
    key = re.sub(r"\s+", " ", u.lower())
    if key in _ALIASES:
        return _ALIASES[key]
    if u in _ALIASES.values():
        return u
    return None  # unknown


Conv = tuple[Callable[[float], float], Callable[[float], float]]  # (to canonical, from canonical)


def _scale(k: float) -> Conv:
    return (lambda v: v * k, lambda v: v / k)


_IDENT: Conv = (lambda v: v, lambda v: v)

# concept -> {source unit -> (to canonical, back)}; canonical units are declared in the registry.
CONVERSIONS: dict[str, dict[str, Conv]] = {
    "c.glucose": {"mg/dL": _scale(1 / 18.0)},
    "c.total_cholesterol": {"mg/dL": _scale(1 / 38.67)},
    "c.hdl_c": {"mg/dL": _scale(1 / 38.67)},
    "c.ldl_c": {"mg/dL": _scale(1 / 38.67)},
    "c.triglycerides": {"mg/dL": _scale(1 / 88.57)},
    "c.creatinine": {"mg/dL": _scale(88.4)},
    "c.hba1c": {"%": (lambda v: (v - 2.15) * 10.929, lambda v: v / 10.929 + 2.15)},
    "c.hemoglobin": {"g/L": _scale(1 / 10.0)},
    "c.vitamin_d_25oh": {"ng/mL": _scale(2.496)},
    "c.platelets": {"10*9/L": _IDENT},
    "c.wbc": {"10*9/L": _IDENT},
    "c.hs_crp": {"mg/dL": _scale(10.0)},
    "c.ferritin": {"ng/mL": _IDENT},
    "c.uacr": {"mg/mmol": _scale(8.84)},
}


@dataclass
class Normalized:
    value: float | None
    unit: str | None
    original_value: str | None
    original_unit: str | None
    flags: list[str] = field(default_factory=list)


def normalize(concept_id: str, value: float | int | str | None, unit: str | None, canonical: str | None) -> Normalized:
    """Convert value/unit to the concept's canonical unit. Unknown units keep the value, flagged."""
    original_value = None if value is None else str(value)
    original_unit = unit
    if value is None:
        return Normalized(None, None, original_value, original_unit)
    try:
        v = float(value)
    except (TypeError, ValueError):
        return Normalized(None, None, original_value, original_unit, ["value_not_numeric"])
    if canonical is None:
        u = ucum(unit)
        return Normalized(v, u, original_value, original_unit, [] if u or unit is None else ["unit_unnormalized"])
    u = ucum(unit) if unit is not None else canonical
    if u == canonical:
        return Normalized(v, canonical, original_value, original_unit)
    conv = CONVERSIONS.get(concept_id, {}).get(u or "")
    if conv is None:
        return Normalized(v, None, original_value, original_unit, ["unit_unnormalized"])
    return Normalized(conv[0](v), canonical, original_value, original_unit)


def convert(concept_id: str, value: float, from_unit: str, to_unit: str) -> float:
    """Convert between any two units known for a concept (through canonical)."""
    f, t = ucum(from_unit), ucum(to_unit)
    if f == t:
        return value
    table = CONVERSIONS.get(concept_id, {})
    if f in table:
        value = table[f][0](value)  # now canonical
        if t in table:
            return table[t][1](value)
        return value
    if t in table:
        return table[t][1](value)
    raise ValueError(f"no conversion for {concept_id}: {from_unit} -> {to_unit}")
