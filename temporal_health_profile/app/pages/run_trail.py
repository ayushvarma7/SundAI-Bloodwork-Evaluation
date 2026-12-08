"""Part 2 run trail page (designdoc2 P2-13, demo steps 2-3): pass-by-pass conflicts, routes and re-ask outcomes,
snapshot lineage, pass 0 (rule plan and panel plan) side by side with the final plan, and a prompt viewer per call
showing each doctor's manifest (blocks, fact ids, cards) with the isolation / boundary / sensitive scan result."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from act.review.decisions import RunView, load_run  # noqa: E402
from act.review.ui_common import get_workspace, pick_run, pretty, seed_button  # noqa: E402
from act.run.scans import scan_run  # noqa: E402

SCAN_TITLES = {"isolation": "Doctor isolation (no doctor saw another doctor's draft or nonce)",
               "boundary": "Track boundary (no prompt contained rule ids, rule text or rule-only variables)",
               "sensitive": "Sensitive data (no sensitive term in any prompt)"}


# ----------------------------------------------------------------------------------------------- data helpers


def lineage_rows(rv: RunView) -> list[dict]:
    return [{"snapshot_id": s["snapshot_id"], "parent": s.get("parent_snapshot_id"), "valid_at": s.get("valid_at"),
             "known_at": s.get("known_at"), "facts": len((s.get("fact_alias") or {})),
             "cards": len(s.get("cards") or []), "focus": s.get("focus")} for s in rv.snapshots]


def pass_rows(rv: RunView) -> list[dict]:
    """One row per pass: conflicts seen (from that pass's consolidated plan), routes, re-ask outcomes."""
    by_pass = {p["pass_no"]: p["body"] for p in rv.consolidated}
    out = []
    for p in rv.record.get("passes") or (rv.plan_dict or {}).get("trail") or []:
        n = p["pass_no"]
        plan = by_pass.get(n) or {}
        conflicts = [f"{c.get('type')}: {c.get('detail')} [{e['entry_id']}]" for e in plan.get("entries", [])
                     for c in e.get("conflicts", [])]
        mon = p.get("monitors") or {}
        out.append({"pass": n, "open_conflicts": p.get("open_conflicts"), "conflicts": conflicts,
                    "routes": [f"{r.get('route')}: {r.get('conflict_id')} ({r.get('reason')})"
                               for r in p.get("routes", [])],
                    "reask": {k[6:]: mon.get(k, 0) for k in ("reask_keep", "reask_change", "reask_drop")},
                    "deference_without_evidence": mon.get("deference_without_evidence", 0),
                    "changed": p.get("changed")})
    return out


def pass0_columns(rv: RunView) -> tuple[list[dict], list[dict], list[dict]]:
    rules = [{"rule_id": fr["rule"]["rule_id"], "priority": fr["rule"]["priority"],
              "retest_days": fr["rule"]["retest_days"], "text": fr["rule"]["action_text_doctor"],
              "urgent": fr.get("urgent")} for fr in rv.pass0.get("rule_plan") or []]
    pp = rv.pass0.get("panel_plan") or {}
    panel = [{"key": p.get("key"), "priority": p.get("priority"), "retest_days": p.get("retest_days"),
              "support": f"{p.get('support', 0)} of {p.get('of', 0)}", "why": p.get("why")}
             for p in pp.get("items", [])]
    panel += [{"key": h.get("key"), "priority": f"hypothesis ({h.get('bucket')})", "retest_days": None,
               "support": f"{h.get('support', 0)} of {h.get('of', 0)}", "why": h.get("name")}
              for h in pp.get("hypotheses", [])]
    final = [{"entry_id": e["entry_id"], "label": e["label"], "priority": e["display_priority"],
              "rules": ", ".join(fr["rule"]["rule_id"] for fr in e["rule_items"]),
              "panel": ", ".join(p["key"] for p in e["panel_items"]), "flags": "; ".join(e.get("flags", []))}
             for e in (rv.plan_dict or {}).get("entries", [])]
    return rules, panel, final


def call_label(c: dict) -> str:
    return f"#{c['call_id']} · pass {c.get('pass_no')} · {c['role']}" + (f" · {c['doctor_id']}" if c.get("doctor_id") else "")


# ----------------------------------------------------------------------------------------------- rendering


def render_scans(scans: dict) -> None:
    st.subheader("Prompt scans")
    for k, title in SCAN_TITLES.items():
        hits = scans.get(k) or []
        if hits:
            st.error(f"{title}: {len(hits)} breach(es)")
            st.dataframe(pd.DataFrame(hits), use_container_width=True, hide_index=True)
        else:
            st.success(f"{title}: 0 breaches")


def render_prompts(ws, rv: RunView) -> None:
    calls = ws.store.calls(rv.run_id)
    st.subheader("Prompt viewer")
    if not calls:
        st.markdown("_no model calls in this run_")
        return
    manifests = [{"doctor": c.get("doctor_id"), "pass": c.get("pass_no"),
                  "blocks": ", ".join((c["meta"].get("manifest") or {}).get("blocks", [])),
                  "fact ids": ", ".join((c["meta"].get("manifest") or {}).get("facts", [])),
                  "cards": ", ".join((c["meta"].get("manifest") or {}).get("cards", []))}
                 for c in calls if c["role"] == "doctor"]
    if manifests:
        st.markdown("**Doctor manifests** (what each doctor was shown)")
        st.dataframe(pd.DataFrame(manifests), use_container_width=True, hide_index=True)
    labels = {call_label(c): c for c in calls}
    pick = st.selectbox("Call", list(labels), key="trail_call")
    c = labels[pick]
    st.caption(f"model {c.get('model')} · prompt {c.get('prompt_version')} · hash {c.get('prompt_hash')} · tokens "
               f"{c.get('tokens_in')} in / {c.get('tokens_out')} out · cache hit {bool(c.get('cache_hit'))}")
    man = c["meta"].get("manifest")
    if man:
        st.json(man, expanded=True)
    with st.expander("System prompt"):
        st.code(c.get("system") or "", language=None)
    for i, b in enumerate(c.get("blocks") or []):
        with st.expander(f"Block {i + 1}"):
            st.code(b if isinstance(b, str) else pretty(b), language=None)
    with st.expander("Response"):
        st.code(c.get("response") or "", language=None)
    if c.get("reasoning"):   # VibeCoded PR-009: only providers that return it (Groq gpt-oss); never shown to a model
        with st.expander("Model reasoning"):
            st.code(c["reasoning"], language=None)


def render_trail(ws, rv: RunView) -> None:
    rec = rv.record
    st.caption(f"Run `{rv.run_id}` · {rv.person_id} · status **{rec.get('status')}** · mode {rec.get('mode')} · "
               f"depth {rec.get('depth')} · loop stop: {(rec.get('review') or {}).get('stop')}")
    if rec.get("seats"):
        st.markdown("Seats: " + ", ".join(f"{k}: {v}" for k, v in sorted(rec["seats"].items())))
    st.subheader("Snapshot lineage")
    st.dataframe(pd.DataFrame(lineage_rows(rv)), use_container_width=True, hide_index=True)
    st.subheader("Passes")
    rows = pass_rows(rv)
    if not rows:
        st.markdown("_no passes recorded_")
    for r in rows:
        with st.container(border=True):
            st.markdown(f"**Pass {r['pass']}** · open conflicts after: {r['open_conflicts']}"
                        + (f" · changed: {r['changed']}" if r["changed"] is not None else ""))
            st.markdown("Conflicts: " + ("; ".join(r["conflicts"]) or "none"))
            st.markdown("Routes: " + ("; ".join(r["routes"]) or "none"))
            st.markdown("Re-ask outcomes: " + ", ".join(f"{k} {v}" for k, v in r["reask"].items())
                        + f" · deference without evidence: {r['deference_without_evidence']}")
    reasks = [c for c in ws.store.calls(rv.run_id) if c["role"] == "reask"]
    if reasks:
        st.markdown("**Re-ask calls**")
        st.dataframe(pd.DataFrame([{"pass": c.get("pass_no"), "doctor": c.get("doctor_id"),
                                    "response": (c.get("response") or "")[:200]} for c in reasks]),
                     use_container_width=True, hide_index=True)
    st.subheader("Pass 0 side by side with the final plan")
    rules, panel, final = pass0_columns(rv)
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown("**Rule plan (pass 0)**")
        st.dataframe(pd.DataFrame(rules), use_container_width=True, hide_index=True)
    with c2:
        st.markdown("**Panel plan (pass 0)**")
        st.dataframe(pd.DataFrame(panel), use_container_width=True, hide_index=True)
    with c3:
        st.markdown(f"**Final plan (pass {(rv.plan_dict or {}).get('pass_no')})**")
        st.dataframe(pd.DataFrame(final), use_container_width=True, hide_index=True)
    render_scans(scan_run(ws.store, ws.cfg, rv.run_id))
    render_prompts(ws, rv)


def main() -> None:
    st.set_page_config(page_title="Run trail · Temporal Health Profile", layout="wide")
    ws = get_workspace()
    seed_button(ws, key="seed_demo_trail")
    rid = pick_run(ws, key="run_pick_trail")
    st.title("Run trail")
    if rid is None:
        st.info("No Part 2 runs yet. Use **Demo setup** in the sidebar.")
        return
    render_trail(ws, load_run(ws.store, rid))


if __name__ == "__main__":
    main()
