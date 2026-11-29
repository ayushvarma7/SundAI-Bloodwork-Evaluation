"""Phase 2: immutable, content-addressed raw document store."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

from accum import rawstore as rawstore_module
from accum.fixtures import load_spec, put_documents
from accum.models import now_utc
from accum.rawstore import RawStore

pytestmark = pytest.mark.unit

META = dict(patient_id="SYN-001", doc_type="clinic_note", authored_at=datetime(2024, 6, 2, tzinfo=timezone.utc),
            authored_precision="day", source="synthetic", synthetic=True, licence="synthetic")


def test_r1_same_bytes_same_id_one_row(tmp_path):
    rs = RawStore(tmp_path)
    a, created_a = rs.put("Removed a tick.\n", **META)
    b, created_b = rs.put("Removed a tick.\r\n", **META)  # normalized line endings
    assert a.doc_id == b.doc_id and created_a and not created_b
    assert rs.count() == 1


def test_r2_no_update_or_delete(tmp_path):
    names = {n.lower() for n in dir(RawStore)}
    assert not any(w in n for n in names for w in ("update", "delete", "remove", "replace", "edit"))
    assert not any(w in n.lower() for n in dir(rawstore_module) for w in ("update", "delete"))
    rs = RawStore(tmp_path)
    doc, _ = rs.put("x", **META)
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        rs.db.execute("UPDATE raw_documents SET licence='changed' WHERE doc_id=?", (doc.doc_id,))
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        rs.db.execute("DELETE FROM raw_documents WHERE doc_id=?", (doc.doc_id,))


def test_r3_synthetic_and_licence_required(tmp_path):
    rs = RawStore(tmp_path)
    meta = dict(META)
    meta.pop("synthetic")
    with pytest.raises(TypeError):
        rs.put("x", **meta)
    with pytest.raises(ValueError):
        rs.put("x", **{**META, "synthetic": None})
    with pytest.raises(ValueError):
        rs.put("x", **{**META, "licence": ""})
    meta = dict(META)
    meta.pop("licence")
    with pytest.raises(TypeError):
        rs.put("x", **meta)


def test_r4_search_scoped_to_patient(mem_ctx):
    lp1 = put_documents(mem_ctx, load_spec("SYN-001"))
    put_documents(mem_ctx, load_spec("SYN-004"))  # also mentions ticks
    hits = mem_ctx.rawstore.search("tick", "SYN-001")
    assert [h.doc_id for h in hits] == [lp1.docs["d2"].doc_id]
    assert all(h.patient_id == "SYN-001" for h in hits)


def test_r5_authored_and_received_separate(mem_ctx):
    lp = put_documents(mem_ctx, load_spec("SYN-001"))
    late = lp.docs["d6"]
    assert late.authored_at.year == 2023
    assert late.received_at.date() == now_utc().date()
