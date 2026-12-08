"""Deterministic identifiers (design doc 5.6)."""
from __future__ import annotations

import hashlib
import json
import unicodedata
import uuid
from datetime import datetime
from typing import Any

_NS = uuid.UUID("6f1c7f0e-6a51-4f8e-9a51-6e6f7a7c0001")


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def normalize_text_bytes(content: bytes | str) -> bytes:
    """Normalize text so trivially different encodings of the same document hash the same."""
    if isinstance(content, bytes):
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            return content  # binary: hash as-is
    else:
        text = content
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n")).strip("\n") + "\n"
    return text.encode("utf-8")


def _canon(value: Any) -> Any:
    if isinstance(value, float):
        return float(f"{value:.10g}")
    if isinstance(value, dict):
        return {str(k): _canon(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_canon(v) for v in value]
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value.strip())
    return value


def canonical_json(value: Any) -> str:
    return json.dumps(_canon(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def doc_id_for(patient_id: str, doc_type: str, authored_at: datetime | None, content: bytes | str) -> str:
    """sha256 over the normalized bytes, scoped by patient, type and authored time (ADR-003)."""
    header = f"{patient_id}\x1f{doc_type}\x1f{authored_at.isoformat() if authored_at else ''}\x1f".encode()
    return "doc_" + sha256_hex(header + normalize_text_bytes(content))[:40]


def fact_id_for(
    patient_id: str,
    concept_id: str,
    subject: str,
    value: Any,
    valid_from: datetime | None,
    doc_id: str,
    span: tuple[int, int] | None,
) -> str:
    parts = [
        patient_id,
        concept_id,
        subject,
        canonical_json(value),
        valid_from.isoformat() if valid_from else "",
        doc_id,
        f"{span[0]}-{span[1]}" if span else "",
    ]
    return "f_" + sha256_hex("|".join(parts))[:40]


def edge_uuid(fact_id: str, version: int) -> str:
    """Graph edge id for one system-time version of a logical fact."""
    return str(uuid.uuid5(_NS, f"{fact_id}:v{version}"))


def node_uuid(group_id: str, name: str) -> str:
    return str(uuid.uuid5(_NS, f"node:{group_id}:{name}"))


def run_id(prefix: str = "run") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"
