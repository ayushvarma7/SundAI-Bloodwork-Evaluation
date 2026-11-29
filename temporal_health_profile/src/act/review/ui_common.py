"""Streamlit glue shared by the Part 2 pages (app/pages/review.py, run_trail.py, registries.py).

The pages find their workspace the way the Part 1 app does (ACCUM_WORKSPACE, ACCUM_NAMESPACE env vars, defaults
from config.yaml), plus:

    ACCUM_FACTSTORE   graphiti (default) or memory
    ACT_WORKDIR       the Part 2 work directory (default <workspace>/part2: runs.sqlite, vocab, exports)

Tests (AppTest) may instead put ready objects into session state before the first run:
    act_ctx (a Part 1 Context), act_workdir (path), act_cfg (a Part 2 Config).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import streamlit as st

from act.review.decisions import (Workspace, card_text, default_config, default_workdir, open_workspace,
                                  resolve_fact, run_choices)


def _settings() -> tuple[str, str, str]:
    from accum import config

    ws = os.environ.get("ACCUM_WORKSPACE") or str(config.resolve_path(config.get("paths.workspace")))
    ns = os.environ.get("ACCUM_NAMESPACE") or config.get("falkordb.graph", "accum")
    return ws, ns, os.environ.get("ACCUM_FACTSTORE", "graphiti")


@st.cache_resource
def _ctx(workspace: str, namespace: str, factstore: str):
    from accum.context import Context

    return Context.create(workspace=workspace, namespace=namespace, factstore=factstore)


@st.cache_resource
def _cfg(workdir: str):
    return default_config(workdir)


def get_workspace() -> Workspace:
    ss = st.session_state
    ws = ss.get("act_ws")
    if ws is not None:
        return ws
    ctx = ss.get("act_ctx") or _ctx(*_settings())
    workdir = Path(ss.get("act_workdir") or default_workdir(ctx))
    cfg = ss.get("act_cfg") or _cfg(str(workdir))
    ws = open_workspace(ctx, cfg=cfg, workdir=workdir)
    ss["act_ws"] = ws
    return ws


def reload_config() -> None:
    """After a vocabulary approval: the next load includes the new enums."""
    _cfg.clear()
    st.session_state.pop("act_ws", None)     # an injected act_cfg (tests) is kept as is


def pick_run(ws: Workspace, key: str = "run_pick") -> str | None:
    """Sidebar run selector (newest first). Returns the run id or None."""
    runs = run_choices(ws.store)
    if not runs:
        return None
    labels = {f"{r['person_id']} · {r['run_id']} · {r.get('status')} · {str(r.get('started_at') or '')[:16]}": r["run_id"]
              for r in runs}
    want = st.session_state.get("act_run_id")
    opts = list(labels)
    idx = next((i for i, k in enumerate(opts) if labels[k] == want), 0)
    choice = st.sidebar.selectbox("Run", opts, index=idx, key=key)
    rid = labels[choice]
    st.session_state["act_run_id"] = rid
    return rid


def seed_button(ws: Workspace, key: str = "seed_demo") -> None:
    with st.sidebar.expander("Demo setup", expanded=not ws.store.runs()):
        st.caption("Loads SYN-001 into Part 1 (if needed) and runs Part 2 on the scripted fake model.")
        if st.button("Run Part 2 on SYN-001 (fake model)", key=key):
            from act.review.decisions import seed_demo

            rid = seed_demo(ws.ctx, ws.workdir, cfg=ws.cfg)
            st.session_state["act_run_id"] = rid
            st.success(f"Run {rid} ready.")


def citation(ws: Workspace, person_id: str, cite: str, alias: dict[str, str], key: str) -> None:
    """A citation that opens the source fact and span (the Part 1 provenance drawer) or the context card."""
    if str(cite).startswith("card:"):
        c = card_text(ws.cfg, cite) or {}
        with st.expander(f"Card {c.get('card_id', cite)}"):
            st.markdown(c.get("text") or c.get("effect") or "_card not in the current library_")
            if c.get("source"):
                st.caption(f"Source: {c.get('source')}" + (f" · {c['url']}" if c.get("url") else ""))
        return
    r = resolve_fact(ws.ctx, person_id, cite, alias)
    if not r or not r.get("found"):
        st.caption(f"`{cite}`: fact not found in Part 1")
        return
    val = r["value"]
    if isinstance(val, dict):
        val = ", ".join(str(x) for x in val.values() if x not in (None, ""))
    with st.expander(f"Source {cite} · {r['concept']} {val if val is not None else ''} {r['unit'] or ''}".strip()):
        st.json({k: r[k] for k in ("fact_id", "concept_id", "kind", "assertion", "value", "unit", "valid_from",
                                   "valid_to", "recorded_at", "provenance")}, expanded=False)
        if r["doc"]:
            d = r["doc"]
            st.caption(f"Source: {d['doc_type']} · authored {d['authored_at']} · received {d['received_at']} · "
                       f"{d['source']}")
            st.markdown(f"<pre style='white-space:pre-wrap'>{r['html']}</pre>", unsafe_allow_html=True)
        else:
            st.info(f"Written by {r['provenance'].get('extractor')} (no source document).")


def pretty(x) -> str:
    return json.dumps(x, indent=1, default=str, sort_keys=True)
