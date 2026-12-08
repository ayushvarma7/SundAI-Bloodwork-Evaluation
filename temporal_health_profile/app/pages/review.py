"""Part 2 review page (designdoc2 P2-13): a clinician reviews one consolidated plan and submits decisions.

Urgent alerts banner; a retraction banner when the plan cites a fact retracted since the run (PR-010, with a note on
each affected entry and hypothesis); entries grouped by label with priority, timing, text, citations (opening the source fact
and span); per entry accept / edit / reject (reason required) / defer; hypotheses confirm / rule out / keep open;
fact corrections, added findings, field requests, rule flags, card feedback, added actions; release to person;
submit. A "Person view preview" mode shows exactly what the person would see.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import streamlit as st  # noqa: E402

from act.consolidate.render import doctor_view, order_entries  # noqa: E402
from act.review.decisions import (CORRECTION_KINDS, HYP_DECISIONS, ITEM_DECISIONS, LABELS,  # noqa: E402
                                  PERSON_SECTIONS, RunView, build_decision, delivery_status, empty_state,
                                  hypothesis_ids, load_run, merged_alias, person_preview, submit,
                                  validate_state)
from act.review.retraction_impact import APPROVED, describe, run_findings  # noqa: E402
from act.review.ui_common import citation, get_workspace, pick_run, seed_button  # noqa: E402

LABEL_TITLES = {"guideline+panel": "Guideline and panel agree", "guideline": "Guideline only",
                "panel": "Panel only", "tracks_disagree": "Tracks disagree"}
LIST_SECTIONS = ("fact_corrections", "added_facts", "field_requests", "rule_flags", "card_feedback", "added_actions")
NO_CHANGE = "(no change)"


# ----------------------------------------------------------------------------------------------- state


def _lk(section: str, run_id: str) -> str:
    return f"rv_{section}__{run_id}"


def collect_state(ss, plan: dict, run_id: str) -> dict:
    """Widget values in session state -> the plain review state dict (see act.review.decisions)."""
    state = empty_state()
    for e in plan.get("entries", []):
        eid = e["entry_id"]
        dec = ss.get(f"dec_{eid}", "defer")
        d = {"decision": dec, "reason": ss.get(f"reason_{eid}", "")}
        if dec == "edit":
            pri, rd = ss.get(f"edit_pri_{eid}", NO_CHANGE), ss.get(f"edit_rd_{eid}", NO_CHANGE)
            d["edits"] = {"priority": None if pri == NO_CHANGE else pri,
                          "retest_days": None if rd in (NO_CHANGE, None) else int(rd),
                          "text": (ss.get(f"edit_text_{eid}") or "").strip() or None}
        state["items"][eid] = d
    for hid in hypothesis_ids(plan):
        dec = ss.get(f"hyp_{hid}", "keep_open")
        reopen = ss.get(f"hyp_reopen_{hid}", 0)
        state["hypotheses"][hid] = {"decision": dec, "reason": ss.get(f"hyp_reason_{hid}", ""),
                                    "reopen_after_days": int(reopen) if reopen else None}
    for sec in LIST_SECTIONS:
        state[sec] = list(ss.get(_lk(sec, run_id), []))
    state["release_to_person"] = bool(ss.get("release_to_person", False))
    return state


def _on_submit(run_id: str) -> None:
    ss = st.session_state
    ws = get_workspace()
    rv = load_run(ws.store, run_id)
    state = collect_state(ss, rv.plan_dict, run_id)
    dec, errs = build_decision(run_id, ss.get("reviewer_id", ""), rv.plan_dict, state)
    ss["review_errors"] = errs
    ss.pop("review_result", None)
    if dec is None:
        return
    try:
        res = submit(ws, rv, dec)
    except ValueError as ex:
        ss["review_errors"] = {"submit": str(ex)}
        return
    ss["review_result"] = res.summary()
    for sec in LIST_SECTIONS:
        ss[_lk(sec, run_id)] = []


def refresh_errors(plan: dict, run_id: str) -> None:
    """Drop submit errors the reviewer has since fixed (validation is re-run on the current widget values)."""
    ss = st.session_state
    old = ss.get("review_errors") or {}
    if not old:
        return
    now = validate_state(plan, collect_state(ss, plan, run_id))
    if (ss.get("reviewer_id") or "").strip() == "":
        now["reviewer"] = "Reviewer id is required."
    ss["review_errors"] = {k: now[k] for k in old if k in now} | ({"submit": old["submit"]} if "submit" in old else {})


def _append(sec: str, run_id: str, row: dict) -> None:
    key = _lk(sec, run_id)
    st.session_state[key] = list(st.session_state.get(key, [])) + [row]


# ----------------------------------------------------------------------------------------------- rendering


def _err(key: str) -> None:
    msg = (st.session_state.get("review_errors") or {}).get(key)
    if msg:
        st.error(msg)


def render_banner(ws, rv: RunView) -> None:
    alerts = list(rv.plan.urgent_alerts if rv.plan else [])
    stored = [a for a in ws.store.alerts(rv.person_id) if a["rule_id"] not in alerts]
    if alerts or stored:
        lines = []
        for a in ws.store.alerts(rv.person_id):
            body = a["body"] if isinstance(a["body"], dict) else {}
            lines.append(f"**{a['rule_id']}** · {body.get('action_text_doctor') or body.get('text') or ''} "
                         f"(alerted {str(a['at'])[:16]})")
        for rid in alerts:
            if not any(rid in ln for ln in lines):
                lines.append(f"**{rid}**")
        st.error("URGENT ALERTS (already sent before any doctor ran)\n\n" + "\n\n".join(f"- {x}" for x in lines))


def retraction_notes(ws, rv: RunView) -> dict[tuple[str, str], list]:
    """(item kind, item id) -> findings: plan items that cite a fact retracted since the run (PR-010)."""
    out: dict[tuple[str, str], list] = {}
    for f in run_findings(ws.ctx, rv):
        out.setdefault((f.item_kind, f.item_id), []).append(f)
    return out


def render_retraction_banner(notes: dict) -> None:
    if not notes:
        return
    findings = [f for fs in notes.values() for f in fs]
    facts = sorted({describe(f.retraction) for f in findings})
    approved = sum(f.level == APPROVED for f in findings)
    st.error(f"RETRACTED EVIDENCE: {len(notes)} item(s) in this plan cite a fact that has been retracted since the run"
             + (f" ({approved} already approved)" if approved else "") + ".\n\n"
             + "\n\n".join(f"- {x}" for x in facts))


def render_retraction_note(notes: dict, kind: str, item_id: str) -> None:
    for f in notes.get((kind, item_id), []):
        st.error(f"Cites {describe(f.retraction)}" + (f" · reviewed: **{f.decision}**" if f.decision else ""))


def render_rule_item(ws, rv, r: dict, alias: dict, eid: str) -> None:
    badge = " · `team judgment`" if r["team_judgment"] else ""
    st.markdown(f"**Guideline {r['rule_id']}**{badge} · priority **{r['priority']}** · retest "
                f"{r['retest_days']} days")
    st.markdown(f"> {r['text']}")
    if r["sensitive_note"]:
        st.warning(r["sensitive_note"])
    if r["needs_signoff"]:
        st.caption(f"Variables awaiting rules-team sign-off: {', '.join(r['needs_signoff'])}")
    for c in r["citations"]:
        st.caption(f"Citation: {c.get('source')} {c.get('section') or ''}"
                   + (f" · grade {c['evidence_grade']}" if c.get("evidence_grade") else "")
                   + (f" · [{c['url']}]({c['url']})" if c.get("url") else ""))
    if r["variables"]:
        st.markdown("Variables used: " + "; ".join(
            f"`{n}` = {v['value']}{' ' + v['unit'] if v['unit'] else ''}" for n, v in r["variables"].items()))
        for n, v in r["variables"].items():
            for fid in v["fact_ids"]:
                citation(ws, rv.person_id, fid, alias, key=f"cite_{eid}_{n}_{fid}")


def render_panel_item(ws, rv, p: dict, alias: dict, eid: str) -> None:
    st.markdown(f"**Panel** `{p['action_type']}` {p['target']} · priority **{p['priority']}**"
                + (f" · retest {p['retest_days']} days" if p.get("retest_days") else "")
                + f" · support {p['support']}")
    st.markdown(f"> {p['text']}")
    if p.get("unverified"):
        st.warning(f"Unverified: {p['unverified']}")
    for c in p["cites"]:
        citation(ws, rv.person_id, c, alias, key=f"cite_{eid}_{c}")


def render_entry(ws, rv, cfg, ent: dict, alias: dict, notes: dict | None = None) -> None:
    eid = ent["entry_id"]
    with st.container(border=True):
        st.markdown(f"#### {ent['display_priority'].upper()} · `{eid}`")
        render_retraction_note(notes or {}, "entry", eid)
        for r in ent["rules"]:
            render_rule_item(ws, rv, r, alias, eid)
        for p in ent["panel"]:
            render_panel_item(ws, rv, p, alias, eid)
        if ent["conflicts"]:
            st.markdown("**Conflicts:** " + "; ".join(f"{c.get('type')}: {c.get('detail')}"
                                                      + (f" ({c['handled']})" if c.get("handled") else "")
                                                      for c in ent["conflicts"]))
        for f in ent["flags"]:
            st.warning(f"Flag: {f}")
        st.session_state.setdefault(f"dec_{eid}", "defer")
        dec = st.radio("Decision", ITEM_DECISIONS, key=f"dec_{eid}", horizontal=True)
        if dec == "edit":
            c1, c2 = st.columns(2)
            c1.selectbox("Priority", [NO_CHANGE] + list(cfg.PRIORITIES), key=f"edit_pri_{eid}")
            c2.selectbox("Retest days", [NO_CHANGE] + list(cfg.RETEST_DAYS), key=f"edit_rd_{eid}")
            st.text_input("Text (panel items: what the person will read; guideline text is never changed)",
                          key=f"edit_text_{eid}")
        if dec in ("reject", "defer", "edit"):
            reason = st.text_input("Reason" + (" (required)" if dec == "reject" else ""), key=f"reason_{eid}")
            if dec == "reject" and not (reason or "").strip():
                st.error("A reason is required to reject this item.")
                return
        _err(f"item:{eid}")


def render_hypotheses(ws, rv, plan: dict, alias: dict, notes: dict | None = None) -> None:
    hyps = plan.get("hypotheses", [])
    st.subheader("Hypotheses")
    if not hyps:
        st.markdown("_none_")
        return
    for h in hyps:
        hid = h.get("hid") or h.get("key")
        with st.container(border=True):
            st.markdown(f"**{h.get('name')}** · bucket `{h.get('bucket')}` · support {h.get('support', 0)} of "
                        f"{h.get('of', 0)} doctors" + (" · **can't miss**" if h.get("cant_miss") else ""))
            render_retraction_note(notes or {}, "hypothesis", str(hid or h.get("name")))
            if h.get("why"):
                st.markdown(f"> {h['why']}")
            for c in h.get("for") or []:
                citation(ws, rv.person_id, c, alias, key=f"hcite_{hid}_{c}")
            st.session_state.setdefault(f"hyp_{hid}", "keep_open")
            dec = st.radio("Decision", HYP_DECISIONS, key=f"hyp_{hid}", horizontal=True)
            if dec == "rule_out":
                st.session_state.setdefault(f"hyp_reopen_{hid}", 0)
                st.number_input("Reopen after days (0 = no expiry)", min_value=0, step=30, key=f"hyp_reopen_{hid}")
            st.text_input("Reason", key=f"hyp_reason_{hid}")
            _err(f"hyp:{hid}")


def _list(sec: str, run_id: str, title: str) -> None:
    rows = st.session_state.get(_lk(sec, run_id), [])
    if rows:
        st.caption(f"{title} to submit:")
        st.json(rows, expanded=False)
        for i in range(len(rows)):
            _err(f"{sec}:{i}")


def render_extras(ws, rv: RunView, alias: dict) -> None:
    rid, cfg = rv.run_id, ws.cfg
    st.subheader("Corrections and feedback")
    with st.expander("Fact corrections"):
        facts = {f"{a} · {fid[:14]}": fid for a, fid in alias.items()}
        if facts:
            pick = st.selectbox("Fact", list(facts), key="fc_fact")
            kind = st.selectbox("Kind", CORRECTION_KINDS, key="fc_kind")
            val = st.text_input("Correct value (wrong_value only)", key="fc_value")
            if st.button("Add correction", key="fc_add"):
                row = {"fact_id": facts[pick], "kind": kind}
                if kind == "wrong_value":
                    row["correct_value"] = val
                _append("fact_corrections", rid, row)
        _list("fact_corrections", rid, "Corrections")
    with st.expander("Added findings"):
        txt = st.text_input("Finding (free text)", key="af_text")
        if st.button("Add finding", key="af_add") and txt.strip():
            _append("added_facts", rid, {"text": txt.strip()})
        _list("added_facts", rid, "Findings")
    with st.expander("Field requests (Part 1 schema registry)"):
        name = st.text_input("Field name", key="fr_name")
        kind = st.selectbox("Kind", ["event", "state", "measurement", "reported"], key="fr_kind")
        desc = st.text_input("Description (the extractor reads this)", key="fr_desc")
        why = st.text_input("Reason", key="fr_reason")
        if st.button("Add field request", key="fr_add"):
            _append("field_requests", rid, {"field": "_".join(name.lower().split()), "kind": kind,
                                            "description": desc.strip(), "why": why.strip()})
        _list("field_requests", rid, "Field requests")
    with st.expander("Rule flags (applicability, for the rules team)"):
        rule_ids = sorted({fr.rule["rule_id"] for e in rv.plan.entries for fr in e.rule_items})
        if rule_ids:
            rule = st.selectbox("Rule", rule_ids, key="rf_rule")
            why = st.text_input("Why it may not apply here", key="rf_reason")
            if st.button("Add rule flag", key="rf_add"):
                _append("rule_flags", rid, {"rule_id": rule, "reason": why.strip()})
        else:
            st.caption("No guideline items in this plan.")
        _list("rule_flags", rid, "Rule flags")
    with st.expander("Card feedback"):
        cards = list(rv.snapshot.get("cards") or [])
        if cards:
            card = st.selectbox("Card", cards, key="cf_card")
            rel = st.checkbox("Relevant to this person", value=True, key="cf_rel")
            note = st.text_input("Note", key="cf_note")
            if st.button("Add card feedback", key="cf_add"):
                _append("card_feedback", rid, {"card_id": card, "relevant": rel, "note": note.strip() or None})
        st.markdown("Propose a new card")
        c1, c2 = st.columns(2)
        pc_id = c1.text_input("Card id", key="pc_id")
        pc_dom = c2.text_input("Domain", key="pc_domain")
        pc_text = st.text_input("Text", key="pc_text")
        pc_src = st.text_input("Source", key="pc_source")
        if st.button("Add proposed card", key="pc_add"):
            _append("card_feedback", rid, {"proposed_card": {"card_id": pc_id.strip(), "domain": pc_dom.strip(),
                                                             "text": pc_text.strip(), "source": pc_src.strip()}})
        _list("card_feedback", rid, "Card feedback")
    with st.expander("Added actions"):
        at = st.selectbox("Action type", list(cfg.ACTION_TYPES) + ["(other)"], key="aa_type")
        other = st.text_input("Other action type", key="aa_other") if at == "(other)" else ""
        tgt = st.text_input("Target", key="aa_target")
        if st.button("Add action", key="aa_add"):
            _append("added_actions", rid, {"action_type": other.strip() if at == "(other)" else at,
                                           "target": tgt.strip()})
        _list("added_actions", rid, "Added actions")


def render_person_preview(ws, rv: RunView, state: dict | None) -> None:
    st.subheader("What the person will see")
    view = person_preview(rv.plan, ws.cfg, state)
    for key, title in PERSON_SECTIONS:
        st.markdown(f"**{title}**")
        items = view.get(key) or []
        st.markdown("\n".join(f"- {t}" for t in items) if items else "_nothing here_")


def render_review(ws, rv: RunView) -> None:
    cfg, plan = ws.cfg, rv.plan_dict
    alias = merged_alias(rv)
    notes = retraction_notes(ws, rv)
    render_retraction_banner(notes)
    refresh_errors(plan, rv.run_id)
    ordered = order_entries(cfg, rv.plan.entries)
    dview = {d["entry_id"]: d for d in doctor_view(rv.plan.model_copy(update={"entries": ordered}), cfg)}
    for label in LABELS:
        ents = [dview[e.entry_id] for e in ordered if e.label == label]
        if not ents:
            continue
        st.subheader(f"{LABEL_TITLES[label]} ({len(ents)})")
        for ent in ents:
            render_entry(ws, rv, cfg, ent, alias, notes)
    if not plan.get("entries"):
        st.info("This plan has no entries.")
    render_hypotheses(ws, rv, plan, alias, notes)
    render_extras(ws, rv, alias)
    st.subheader("Submit")
    st.session_state.setdefault("reviewer_id", "clinician")
    st.text_input("Reviewer id", key="reviewer_id")
    st.toggle("Release to person", key="release_to_person")
    st.button("Submit review", key="submit_review", type="primary", on_click=_on_submit, args=(rv.run_id,))
    errs = st.session_state.get("review_errors") or {}
    if errs:
        st.error("Not submitted: " + "; ".join(errs.values()))
    if st.session_state.get("review_result"):
        st.success("Review submitted.")
        st.json(st.session_state["review_result"], expanded=False)


WIDGET_PREFIXES = ("dec_", "reason_", "edit_pri_", "edit_rd_", "edit_text_", "hyp_", "release_to_person",
                   "reviewer_id")


def persist_widgets() -> None:
    """Keep decisions when their widgets are not rendered (person preview mode): re-assigning a widget key turns
    it into plain session state that Streamlit doesn't clean up."""
    ss = st.session_state
    for k in list(ss.keys()):
        if isinstance(k, str) and k.startswith(WIDGET_PREFIXES):
            ss[k] = ss[k]


def main() -> None:
    st.set_page_config(page_title="Review · Temporal Health Profile", layout="wide")
    persist_widgets()
    ws = get_workspace()
    seed_button(ws)
    rid = pick_run(ws)
    if rid is None:
        st.title("Review")
        st.info("No Part 2 runs yet. Use **Demo setup** in the sidebar to run SYN-001 on the fake model.")
        return
    rv = load_run(ws.store, rid)
    st.title(f"Review · {rv.person_id}")
    if rv.plan is None:
        st.warning(f"Run {rid} has no plan yet (status {rv.record.get('status')}).")
        return
    render_banner(ws, rv)
    ds = delivery_status(ws, rv)
    st.caption(f"Run `{rid}` · status **{rv.record.get('status')}** · mode {rv.record.get('mode')} · depth "
               f"{rv.record.get('depth')} · review "
               + ("required: " + ", ".join(ds["reasons"]) if ds["review_required"] else "not required")
               + (f" · {len(rv.reviews)} review(s) submitted" if rv.reviews else ""))
    mode = st.radio("View", ["Clinician review", "Person view preview"], horizontal=True, key="view_mode")
    if mode == "Person view preview":
        render_person_preview(ws, rv, collect_state(st.session_state, rv.plan_dict, rid))
    else:
        render_review(ws, rv)


if __name__ == "__main__":
    main()
