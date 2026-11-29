"""Phase 12: Streamlit AppTest smoke tests."""
from __future__ import annotations

import os
import uuid
from datetime import date
from pathlib import Path

import pytest

from accum.context import Context
from accum.fixtures import load_patient
from accum.registry.store import FieldProposal

pytestmark = pytest.mark.graph

APP = str(Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py")


@pytest.fixture()
def app_env(tmp_path, falkor, monkeypatch):
    ws, ns = tmp_path / "ui_ws", f"ui{uuid.uuid4().hex[:8]}"
    ctx = Context.create(workspace=ws, namespace=ns)
    load_patient(ctx, "SYN-001")
    monkeypatch.setenv("ACCUM_WORKSPACE", str(ws))
    monkeypatch.setenv("ACCUM_NAMESPACE", ns)
    yield ctx
    ctx.factstore.drop_namespace()


def _text(at) -> str:
    return "\n".join(m.value for m in at.markdown)


def test_ui1_renders_and_slider_changes_dose(app_env):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    at.slider(key="valid_t").set_value(date(2026, 6, 1)).run()
    assert not at.exception
    assert "1000 mg" in _text(at) and "500 mg" not in _text(at)
    at.slider(key="valid_t").set_value(date(2024, 9, 1)).run()
    assert "500 mg" in _text(at) and "1000 mg" not in _text(at)


def test_ui2_approve_proposal_runs_backfill(app_env):
    from streamlit.testing.v1 import AppTest

    ctx = app_env
    res = ctx.registry.add(FieldProposal(name="vitamin D level", kind="measurement",
                                         description="Serum vitamin D level measured in blood.",
                                         value_type={"value": "number", "unit": "optional"}), created_by="t")
    assert res.status == "review"
    before = ctx.outbox.count("backfill_done")
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    at.button(key=f"approve_{res.review_id}").click().run()
    assert not at.exception, at.exception
    assert ctx.outbox.count("backfill_done") == before + 1
