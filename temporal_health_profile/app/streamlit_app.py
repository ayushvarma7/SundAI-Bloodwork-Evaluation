"""Temporal Health Profile, Part 1: demo UI.

    streamlit run app/streamlit_app.py

Makes the two clocks and the dynamic schema visible: a valid-time slider, an "as known at" control, per-concept
timelines (closed intervals greyed), a provenance drawer with the source span highlighted, the schema registry
with its review queue (approve -> backfill), and the event log.
"""
from __future__ import annotations

import html
import os
import shutil
import sys
from datetime import date, datetime, time, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from accum import config  # noqa: E402
from accum.backfill import queued_jobs, run_queued  # noqa: E402
from accum.context import Context  # noqa: E402
from accum.fixtures import load_patient, load_spec, put_documents  # noqa: E402
from accum.llm_cache import has_credentials  # noqa: E402
from accum.models import FactKind, now_utc  # noqa: E402
from accum.part2_api import Part2API  # noqa: E402
from accum.registry.store import FieldProposal  # noqa: E402

st.set_page_config(page_title="Temporal Health Profile", layout="wide")

WORKSPACE = os.environ.get("ACCUM_WORKSPACE") or str(config.resolve_path(config.get("paths.workspace")))
NAMESPACE = os.environ.get("ACCUM_NAMESPACE") or config.get("falkordb.graph", "accum")


@st.cache_resource
def get_ctx(workspace: str, namespace: str) -> Context:
    return Context.create(workspace=workspace, namespace=namespace)


def dt(d: date) -> datetime:
    return datetime.combine(d, time(23, 59, 59), tzinfo=timezone.utc)


def fmt_value(f) -> str:
    v = f.value
    if isinstance(v, dict):
        return ", ".join(str(x) for x in v.values() if x not in (None, ""))
    if isinstance(v, float):
        return f"{v:.3g}"
    return "" if v is None else str(v)


ctx = get_ctx(WORKSPACE, NAMESPACE)
api = Part2API(ctx)

# ------------------------------------------------------------------------------------------------ sidebar: demo setup

st.sidebar.title("Temporal Health Profile")
st.sidebar.caption(f"Workspace `{Path(WORKSPACE).name}` · graph namespace `{NAMESPACE}` · "
                   f"LLM {'available' if has_credentials() else 'not configured (golden-label writer used)'}")

with st.sidebar.expander("Demo setup", expanded=not ctx.factstore.patients()):
    if st.button("Load SYN-001 up to Feb 2025", key="load_syn001"):
        load_patient(ctx, "SYN-001", only=["d1", "d2", "d3", "d4"])
        st.success("SYN-001 loaded (notes through 2025-02-01).")
    if st.button("Ingest 2025-06-10 note (dose change)", key="ingest_d5"):
        if has_credentials():
            from accum.pipeline import ingest_document

            lp = put_documents(ctx, load_spec("SYN-001"), only=["d5"])
            ingest_document(ctx, lp.docs["d5"])
        else:
            load_patient(ctx, "SYN-001", only=["d5"])
        st.success("2025-06-10 note ingested: 500 mg closes, 1000 mg opens.")
    if st.button("Ingest late 2023 LDL report (received today)", key="ingest_d6"):
        load_patient(ctx, "SYN-001", only=["d6"])
        st.success("Late lab report ingested: LDL dated 2023-08-14, recorded today.")
    if st.button("Load SYN-002 … SYN-005", key="load_others"):
        for p in ("SYN-002", "SYN-003", "SYN-004", "SYN-005"):
            load_patient(ctx, p)
        st.success("Synthetic patients loaded (golden-label writer; provisional findings need the LLM).")
    if st.button("Load 200 NHANES adults", key="load_nhanes"):
        from accum.ingest.structured.nhanes import read_csv, sample_rows
        from accum.ingest.structured.nhanes_split import rows_in_split
        from accum.pipeline import ingest_nhanes_rows

        csv_path = config.resolve_path(config.get("nhanes.csv"))
        if not csv_path.exists():
            st.error("Run `python scripts/build_nhanes_2017_2020.py` first.")
        else:
            header, rows = read_csv(csv_path)
            stats = ingest_nhanes_rows(ctx, sample_rows(rows_in_split(rows, "train"), 200, 42), header)
            st.success(f"NHANES: {stats['rows']} rows, {stats['facts']} new facts.")
    st.divider()
    confirm = st.checkbox("I want to wipe this demo workspace", key="confirm_reset")
    if st.button("Reset demo database", key="reset", disabled=not confirm):
        ctx.factstore.drop_namespace()
        get_ctx.clear()
        shutil.rmtree(WORKSPACE, ignore_errors=True)
        st.rerun()

# ------------------------------------------------------------------------------------------------ sidebar: clocks

patients = sorted(set(ctx.factstore.patients()) | set(ctx.rawstore.patients()))
if not patients:
    st.info("No patients yet. Use **Demo setup** in the sidebar to load SYN-001.")
    st.stop()

default_idx = patients.index("SYN-001") if "SYN-001" in patients else 0
patient = st.sidebar.selectbox("Patient", patients, index=default_idx, key="patient")
valid_d = st.sidebar.slider("Valid time (true for the patient on)", min_value=date(2016, 1, 1),
                            max_value=date(2026, 12, 31), value=date.today(), key="valid_t")
known_mode = st.sidebar.radio("As known at", ["now", "same as valid time", "custom"], key="known_mode")
if known_mode == "custom":
    known_d = st.sidebar.date_input("System time", value=date.today(), key="known_d")
    known_at = dt(known_d)
elif known_mode == "same as valid time":
    known_at = dt(valid_d)
else:
    known_at = now_utc()
valid_at = dt(valid_d)

# ------------------------------------------------------------------------------------------------ main

st.title(f"{patient}")
st.caption(f"What was true on **{valid_d.isoformat()}**, according to what the system knew at "
           f"**{known_at.strftime('%Y-%m-%d %H:%M UTC')}**.")

tab_profile, tab_timeline, tab_prov, tab_schema, tab_events, tab_search, tab_eval = st.tabs(
    ["Profile", "Timeline", "Provenance", "Schema registry", "Events", "Search", "Eval report"])

views = ctx.views.as_of(patient, valid_at=valid_at, known_at=known_at)

with tab_profile:
    meds = [v for v in views if v.fact.concept_id == "c.medication" and v.fact.subject == "patient"]
    allergies = [v for v in views if v.fact.concept_id == "c.allergy"]
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Medications")
        if meds:
            for v in meds:
                st.markdown(f"- **{v.fact.value.get('name', '?')}** {v.fact.value.get('dose') or ''} "
                            f"{v.fact.value.get('frequency') or ''} · since {v.fact.valid_from:%Y-%m-%d}"
                            + (" · *time uncertain*" if v.time_uncertain else ""))
        else:
            st.markdown("_none recorded at this time_")
    with c2:
        st.subheader("Allergies")
        if allergies:
            for v in allergies:
                st.markdown(f"- **{v.fact.value.get('name', '?')}** ({v.fact.assertion})"
                            + (f", {v.fact.value.get('reaction')}" if v.fact.value.get("reaction") else ""))
        else:
            st.markdown("_none recorded at this time_")
    st.subheader("All facts in this slice")
    rows = []
    for v in views:
        f = v.fact
        c = ctx.registry.get(f.concept_id)
        rows.append({
            "concept": c.name if c else f.concept_id, "value": fmt_value(f), "unit": f.unit or "",
            "assertion": f.assertion, "subject": f.relation if f.subject == "family_member" else "patient",
            "kind": f.kind.value, "valid from": f.valid_from, "valid to": f.valid_to,
            "precision": f.valid_precision.value, "time uncertain": v.time_uncertain,
            "inferred": f.is_inferred, "recorded": f.recorded_at, "fact_id": f.fact_id[:12],
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

with tab_timeline:
    concepts = sorted({f.concept_id for f in ctx.factstore.versions(patient)})
    if concepts:
        pick = st.selectbox("Concept", concepts, index=concepts.index("c.medication") if "c.medication" in concepts else 0,
                            key="tl_concept")
        tl = ctx.views.timeline(patient, pick)
        data = []
        for v in tl:
            f = v.fact
            start = f.valid_from or datetime(2016, 1, 1, tzinfo=timezone.utc)
            end = f.valid_to or (now_utc() if f.kind == FactKind.STATE else start)
            state = "retracted" if v.retracted else ("closed" if v.closed else "open")
            data.append({"label": fmt_value(f) or f.assertion, "start": start, "end": end, "state": state,
                         "assertion": f.assertion, "recorded": f.recorded_at, "precision": f.valid_precision.value})
        df = pd.DataFrame(data)
        color = alt.Color("state:N", scale=alt.Scale(domain=["open", "closed", "retracted"],
                                                     range=["#2f6fdb", "#b9b9b9", "#d9534f"]))
        bars = alt.Chart(df).mark_bar(height=14).encode(
            x=alt.X("start:T", title="valid time"), x2="end:T", y=alt.Y("label:N", title=None), color=color,
            tooltip=["label", "start", "end", "state", "assertion", "recorded", "precision"])
        points = alt.Chart(df).mark_point(filled=True, size=80).encode(
            x="start:T", y="label:N", color=color, tooltip=["label", "start", "state", "recorded"])
        rule = alt.Chart(pd.DataFrame({"t": [valid_at]})).mark_rule(strokeDash=[4, 4]).encode(x="t:T")
        st.altair_chart(bars + points + rule, use_container_width=True)
        st.dataframe(df, use_container_width=True, hide_index=True)

with tab_prov:
    believed = ctx.views.as_known_at(patient, known_at)
    if believed:
        labels = {f"{ctx.registry.get(v.fact.concept_id).name if ctx.registry.get(v.fact.concept_id) else v.fact.concept_id}"
                  f" · {fmt_value(v.fact) or v.fact.assertion} · {v.fact.valid_from:%Y-%m-%d}"
                  if v.fact.valid_from else f"{v.fact.concept_id} · {fmt_value(v.fact)}": v for v in believed}
        choice = st.selectbox("Fact", list(labels), key="prov_fact")
        f = labels[choice].fact
        st.json({"fact_id": f.fact_id, "version": f.version, "kind": f.kind.value, "assertion": f.assertion,
                 "label_role": f.label_role.value, "valid": [str(f.valid_from), str(f.valid_to), f.valid_precision.value],
                 "system": [str(f.recorded_at), str(f.superseded_at)], "provenance": f.provenance.model_dump(),
                 "flags": f.flags, "original": [f.original_value, f.original_unit], "attributes": f.attributes},
                expanded=False)
        doc = ctx.rawstore.get(f.provenance.doc_id)
        if doc:
            st.caption(f"Source: {doc.doc_type} · authored {doc.authored_at} · received {doc.received_at} · "
                       f"{doc.source} · synthetic={doc.synthetic} · licence={doc.licence}")
            text = ctx.rawstore.text(doc.doc_id)
            if f.provenance.span:
                a, b = f.provenance.span
                body = (html.escape(text[:a]) + "<mark>" + html.escape(text[a:b]) + "</mark>" + html.escape(text[b:]))
            else:
                body = html.escape(text)
            st.markdown(f"<pre style='white-space:pre-wrap'>{body}</pre>", unsafe_allow_html=True)
        else:
            st.info(f"Written by {f.provenance.extractor} (no source document).")

with tab_schema:
    latest = ctx.registry.latest()
    st.caption(f"Registry version {ctx.registry.version}")
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Provisional concepts")
        prov = [c for c in latest if c.status == "provisional"]
        if not prov:
            st.markdown("_none_")
        for c in prov:
            st.markdown(f"**{c.name}** `{c.concept_id}` · {c.kind.value} · {c.description}")
            if st.button("Promote to active", key=f"promote_{c.concept_id}"):
                ctx.registry.promote(c.concept_id, created_by="ui:reviewer", reason="approved in demo UI")
                run_queued(ctx, strict=False)
                st.rerun()
    with c2:
        st.subheader("Review queue")
        reviews = ctx.registry.reviews()
        if not reviews:
            st.markdown("_empty_")
        for r in reviews:
            p = r["payload"].get("proposal", r["payload"])
            st.markdown(f"**#{r['review_id']} {r['op']}** {p.get('name', '')} — {r['reason']}"
                        + (f" (pointer `{r['pointer']}`)" if r["pointer"] else ""))
            b1, b2, b3 = st.columns(3)
            if b1.button("Approve", key=f"approve_{r['review_id']}"):
                ctx.registry.approve(r["review_id"], "ui:reviewer")
                reports = run_queued(ctx, strict=False)
                st.session_state["last_backfill"] = [
                    {"concept": x.concept_id, "processed": len(x.processed), "facts": len(x.facts_written),
                     "incomplete": x.incomplete, "errors": x.errors} for x in reports]
                st.rerun()
            if r["pointer"] and r["op"] == "ADD" and b2.button("Approve as alias", key=f"alias_{r['review_id']}"):
                ctx.registry.approve(r["review_id"], "ui:reviewer", as_alias_of=r["pointer"])
                st.rerun()
            if b3.button("Reject", key=f"reject_{r['review_id']}"):
                ctx.registry.reject(r["review_id"], "ui:reviewer", "rejected in demo UI")
                st.rerun()
    if st.session_state.get("last_backfill"):
        st.info(f"Backfill: {st.session_state['last_backfill']}")

    st.subheader("Act as Part 2: request a field")
    with st.form("request_field"):
        name = st.text_input("Name", value="tick_exposure")
        aliases = st.text_input("Aliases (comma separated)", value="tick bite, tick contact")
        kind = st.selectbox("Kind", ["event", "state", "measurement"], index=0)
        desc = st.text_area("Description (the extractor reads this)",
                            value="Documented or patient-reported tick bite, or time spent in tick habitat.")
        reason = st.text_input("Reason", value="Distinguish Lyme arthritis from reactive arthritis")
        if st.form_submit_button("Request field"):
            vt = ({"status": ["present", "absent", "unknown"], "date": "optional", "location": "optional"}
                  if kind != "measurement" else {"value": "number", "unit": "optional"})
            res = api.request_fields([FieldProposal(name=name, aliases=[a.strip() for a in aliases.split(",") if a.strip()],
                                                    kind=kind, description=desc, value_type=vt)],
                                     requested_by="part2:ui", reason=reason)
            st.session_state["last_request"] = res[0].model_dump()
    if st.session_state.get("last_request"):
        st.write(st.session_state["last_request"])
    jobs = queued_jobs(ctx)
    if jobs:
        st.markdown(f"{len(jobs)} backfill job(s) queued: " + ", ".join(j["concept_id"] for j in jobs))
        if st.button("Run backfill now", key="run_backfill"):
            reports = run_queued(ctx, strict=False)
            st.session_state["last_backfill"] = [
                {"concept": x.concept_id, "processed": len(x.processed), "facts": len(x.facts_written),
                 "incomplete": x.incomplete, "errors": x.errors} for x in reports]
            st.rerun()
    st.subheader("Active concepts")
    st.dataframe(pd.DataFrame([{"concept_id": c.concept_id, "name": c.name, "kind": c.kind.value, "version": c.version,
                                "status": c.status, "loinc": c.ontology.get("loinc"), "hpo": c.ontology.get("hpo"),
                                "created_by": c.created_by} for c in latest]), use_container_width=True, hide_index=True)

with tab_events:
    ev = ctx.outbox.poll()[-300:][::-1]
    st.dataframe(pd.DataFrame([{"id": e.event_id, "type": e.type, "patient": e.patient_id, "fact": (e.fact_id or "")[:12],
                                "at": e.at, "payload": str(e.payload)[:160]} for e in ev]),
                 use_container_width=True, hide_index=True)

with tab_search:
    q = st.text_input("Semantic search over this patient's facts (Graphiti hybrid search)", key="search_q")
    if q:
        from accum.search import semantic_search

        hits = semantic_search(ctx, patient, q)
        st.dataframe(pd.DataFrame([{"concept": h.concept_id, "value": fmt_value(h), "assertion": h.assertion,
                                    "valid from": h.valid_from} for h in hits]), use_container_width=True, hide_index=True)

with tab_eval:
    report = ROOT / "eval" / "report.md"
    st.markdown(report.read_text() if report.exists() else "Run `python eval/run_eval.py` to produce the report.")
