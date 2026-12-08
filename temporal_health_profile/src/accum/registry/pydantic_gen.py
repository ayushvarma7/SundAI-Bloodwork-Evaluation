"""Turn active registry concepts into Pydantic entity types at runtime (pydantic.create_model)."""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, create_model

from accum.registry.shapes import parse_field

_PY = {"number": float, "string": str, "integer": int, "boolean": bool}


def _class_name(concept_id: str) -> str:
    return "".join(part.capitalize() for part in concept_id.replace("c.", "", 1).replace("-", "_").split("_")) or "Concept"


def model_for(concept) -> type[BaseModel]:
    fields: dict[str, Any] = {}
    for name, spec in concept.value_type.items():
        f = parse_field(spec)
        if f["enum"]:
            typ: Any = Literal[tuple(f["enum"])]  # type: ignore[valid-type]
        else:
            typ = _PY[f["type"]]
        if f["required"]:
            fields[name] = (typ, Field(...))
        else:
            fields[name] = (Optional[typ], Field(None))
    model = create_model(  # type: ignore[call-overload]
        _class_name(concept.concept_id),
        __config__=ConfigDict(extra="forbid"),
        __doc__=concept.description,
        **fields,
    )
    return model


def entity_types(concepts) -> dict[str, type[BaseModel]]:
    """Entity types for the extractor (and for Graphiti's add_episode(entity_types=...))."""
    return {_class_name(c.concept_id): model_for(c) for c in concepts}
