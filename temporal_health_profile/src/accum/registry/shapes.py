"""The registry's value_type mini-language and the JSON Schema it declares."""
from __future__ import annotations

from typing import Any

_TYPES = {"number", "string", "integer", "boolean"}


def parse_field(spec: Any) -> dict[str, Any]:
    """Return {"type": ..., "required": bool, "enum": [...]|None} for one value_type entry."""
    if isinstance(spec, list):
        return {"type": "string", "required": True, "enum": [str(x) for x in spec]}
    if not isinstance(spec, str):
        raise ValueError(f"bad value_type spec {spec!r}")
    s = spec.strip()
    if s == "optional":
        return {"type": "string", "required": False, "enum": None}
    required = not s.endswith("?")
    base = s.rstrip("?")
    if base not in _TYPES:
        raise ValueError(f"unknown value_type {spec!r}")
    return {"type": base, "required": required, "enum": None}


def declared_schema(value_type: dict[str, Any]) -> dict[str, Any]:
    """JSON Schema the registry declares for a concept's value shape."""
    props: dict[str, Any] = {}
    required: list[str] = []
    for name, spec in value_type.items():
        f = parse_field(spec)
        p: dict[str, Any] = {"type": f["type"]}
        if f["enum"]:
            p["enum"] = f["enum"]
        props[name] = p
        if f["required"]:
            required.append(name)
    return {"type": "object", "properties": props, "required": sorted(required), "additionalProperties": False}


def normalized_shape(schema: dict[str, Any]) -> dict[str, Any]:
    """Reduce a JSON Schema (ours or Pydantic's) to {field: (type, enum, required)} for comparison."""
    defs = schema.get("$defs", {})
    out = {}
    req = set(schema.get("required", []))
    for name, p in schema.get("properties", {}).items():
        if "$ref" in p:
            p = defs[p["$ref"].split("/")[-1]]
        if "anyOf" in p:  # Optional[...] in Pydantic: anyOf [X, null]
            non_null = [x for x in p["anyOf"] if x.get("type") != "null"]
            p = non_null[0] if non_null else p
            if "$ref" in p:
                p = defs[p["$ref"].split("/")[-1]]
        enum = tuple(sorted(p["enum"])) if "enum" in p else None
        out[name] = (p.get("type", "string"), enum, name in req)
    return out
