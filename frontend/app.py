"""Streamlit demo: Doctor, Patient, Grader and Results views over the deterministic rule engine.

Run:  streamlit run frontend/app.py
Calls the backend Python package directly (no server needed). Decision support, not a diagnosis.
"""
from __future__ import annotations

import csv
import json
import os
import sys
from datetime import date
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
from app.guideline.engine import compare_screening, plan  # noqa: E402
from app.guideline.grader import GraderError, grade  # noqa: E402
from app.guideline.api import demo_patients  # noqa: E402
from app.guideline.rules import get_rule  # noqa: E402

st.set_page_config(page_title="Bloodwork → Action", page_icon="🩸", layout="wide")

PRIORITY_STYLE = {"urgent": ("#b42318", "URGENT"), "high": ("#c4320a", "HIGH"),
                  "moderate": ("#946200", "MODERATE"), "routine": ("#475467", "ROUTINE")}
STATUS_STYLE = {"matched": ("#067647", "✓ matched"), "missed": ("#b42318", "✗ missed"),
                "interval_mismatch": ("#b54708", "⏱ wrong interval"), "extra": ("#475467", "＋ extra (no rule)")}
BANNER = ("⚠️ **Decision support, not a diagnosis.** These suggestions flag results that cross published guideline "
          "thresholds. A single lab result is never a diagnosis. Discuss every item with a clinician.")

# Display zones for the threshold strips (visual only; rule logic lives in rules/rule_table.csv)
ZONES = {
    "hba1c": ("HbA1c", "%", 4, 12, [(4, 5.7, "normal"), (5.7, 6.5, "prediabetes range"), (6.5, 12, "diabetes range")]),
    "fpg": ("Fasting glucose", "mg/dL", 60, 320, [(60, 100, "normal"), (100, 126, "prediabetes range"), (126, 320, "diabetes range")]),
    "uacr": ("Urine albumin/creatinine", "mg/g", 0, 300, [(0, 30, "normal"), (30, 300, "elevated")]),
    "egfr": ("eGFR (CKD-EPI 2021)", "mL/min/1.73m²", 0, 130, [(0, 60, "reduced"), (60, 130, "normal")]),
    "sbp": ("Systolic BP (mean)", "mmHg", 90, 180, [(90, 130, "at target"), (130, 180, "above target")]),
    "dbp": ("Diastolic BP (mean)", "mmHg", 50, 110, [(50, 80, "at target"), (80, 110, "above target")]),
    "ldl": ("LDL-C", "mg/dL", 0, 220, [(0, 70, "low"), (70, 100, "borderline"), (100, 220, "high")]),
    "tg": ("Triglycerides", "mg/dL", 0, 700, [(0, 150, "normal"), (150, 500, "high"), (500, 700, "severe")]),
    "fib4": ("FIB-4 (liver fibrosis score)", "index", 0, 5, [(0, 1.3, "low"), (1.3, 2.67, "borderline"), (2.67, 5, "high")]),
    "hemoglobin": ("Hemoglobin", "g/dL", 6, 18, [(6, 12, "reduced"), (12, 18, "normal")]),
}
ZONE_COLOR = {"normal": "#d1fadf", "at target": "#d1fadf", "low": "#d1fadf", "prediabetes range": "#fef0c7",
              "borderline": "#fef0c7", "high": "#fef0c7", "elevated": "#fee4e2", "diabetes range": "#fee4e2",
              "reduced": "#fee4e2", "above target": "#fee4e2", "severe": "#fee4e2"}


@st.cache_data
def load_papers() -> dict[str, list[dict]]:
    path = REPO / "evidence" / "papers.csv"
    if not path.exists():
        return {}
    out: dict[str, list[dict]] = {}
    for r in csv.DictReader(open(path)):
        for rid in r["rule_ids"].split(";"):
            out.setdefault(rid, []).append(r)
    return out


def badge(text: str, color: str) -> str:
    return (f"<span style='background:{color};color:white;padding:2px 8px;border-radius:10px;"
            f"font-size:0.75rem;font-weight:600;white-space:nowrap'>{text}</span>")


def threshold_strip(key: str, value: float) -> alt.Chart:
    label, unit, lo, hi, zones = ZONES[key]
    v = min(max(value, lo), hi)
    zdf = pd.DataFrame([{"start": a, "end": b, "zone": z} for a, b, z in zones])
    base = alt.Chart(zdf).mark_rect(height=22, cornerRadius=4).encode(
        x=alt.X("start:Q", scale=alt.Scale(domain=[lo, hi]), title=None),
        x2="end:Q",
        color=alt.Color("zone:N", scale=alt.Scale(domain=[z for _, _, z in zones],
                                                  range=[ZONE_COLOR[z] for _, _, z in zones]), legend=None),
        tooltip=["zone", "start", "end"])
    marker = alt.Chart(pd.DataFrame({"v": [v], "lbl": [f"{value:g} {unit}"]})).mark_tick(
        color="#101828", thickness=3, size=30).encode(x="v:Q", tooltip=["lbl"])
    text = alt.Chart(pd.DataFrame({"v": [v], "lbl": [f"{value:g}"]})).mark_text(
        dy=-20, fontWeight="bold", color="#101828").encode(x="v:Q", text="lbl")
    return (base + marker + text).properties(height=45, title=alt.Title(f"{label} ({unit})", fontSize=12, anchor="start"))


def panel_editor(p: dict, pid: str) -> dict:
    """Sidebar form to tweak the selected panel."""
    p = json.loads(json.dumps(p))
    labs = p.setdefault("labs", {})
    with st.sidebar.expander("Edit panel", expanded=False):
        p["age"] = st.number_input("Age", 18, 100, int(p["age"]))
        p["sex"] = st.selectbox("Sex", ["F", "M"], index=["F", "M"].index(p["sex"]))
        p["has_diabetes"] = st.checkbox("Known diabetes", p.get("has_diabetes", False))
        p["bmi"] = st.number_input("BMI", 10.0, 80.0, float(p.get("bmi") or 25.0), 0.1)
        for k, lbl, step in [("hba1c", "HbA1c %", 0.1), ("fasting_glucose", "Fasting glucose mg/dL", 1.0),
                             ("uacr", "UACR mg/g", 1.0), ("creatinine", "Creatinine mg/dL", 0.05),
                             ("ldl_c", "LDL mg/dL", 1.0), ("triglycerides", "TG mg/dL", 1.0),
                             ("random_glucose", "Random glucose mg/dL", 1.0), ("ast", "AST U/L", 1.0),
                             ("alt", "ALT U/L", 1.0), ("platelets", "Platelets 10^3/uL", 1.0),
                             ("hemoglobin", "Hemoglobin g/dL", 0.1)]:
            cur = labs.get(k)
            on = st.checkbox(f"Include {lbl}", cur is not None, key=f"on_{k}_{pid}")
            if on:
                labs[k] = st.number_input(lbl, 0.0, 5000.0, float(cur if cur is not None else 0.0), step, key=f"v_{k}_{pid}")
            else:
                labs.pop(k, None)
        p["on_statin"] = st.checkbox("On statin", p.get("on_statin", False))
        p["family_hx_diabetes"] = st.checkbox("Family history of diabetes", p.get("family_hx_diabetes", False))
    return p


# ---------------------------------------------------------------- sidebar
pts = demo_patients()
st.sidebar.title("🩸 Bloodwork → Action")
choice = st.sidebar.radio("Demo patient", list(pts), format_func=lambda k: pts[k].get("label", k))
panel = panel_editor(pts[choice], choice)
panel["panel_date"] = st.sidebar.date_input("Panel date", date.fromisoformat(panel["panel_date"])).isoformat()
st.sidebar.caption("Rules: `rules/rule_table.csv` · Sources: ADA Standards of Care 2026, USPSTF 2021, KDIGO 2022")

try:
    result = plan(panel)
except Exception as e:  # bad edits
    st.error(f"Could not analyze this panel: {e}")
    st.stop()
cmp_ = compare_screening(panel)
papers = load_papers()
d = result["derived"]

st.info(BANNER)
doctor, patient, grader_tab, results_tab = st.tabs(["🩺 Doctor", "🙂 Patient", "⚖️ Grader", "📊 Results"])

# ---------------------------------------------------------------- doctor
with doctor:
    st.subheader(f"{panel.get('label', choice)} · pathway {result['pathway']} "
                 f"({'known diabetes: monitoring' if result['pathway'] == 'B' else 'screening'})")
    for w in result["warnings"]:
        st.warning(w)
    left, right = st.columns([1.05, 1])
    with left:
        st.markdown("**Values vs thresholds**")
        shown = [k for k in ZONES if d.get(k) is not None]
        for k in shown:
            st.altair_chart(threshold_strip(k, d[k]), width="stretch")
        if not shown:
            st.caption("No labs in this panel.")
    with right:
        st.markdown("**Ranked actions**")
        for a in result["actions"]:
            col, lbl = PRIORITY_STYLE[a["priority"]]
            cites = "; ".join(f"{c['source']} {c['section']}" for c in a["citations"])
            st.markdown(
                f"{badge(f'#{a['rank']} {lbl}', col)} &nbsp; **due {a['due_date']}** "
                f"<span style='color:#667085'>({a['retest_days']} d)</span><br>{a['action']}<br>"
                f"<span style='color:#475467;font-size:0.85rem'>rule {', '.join(a['rule_ids'])} · {cites}"
                f"{' · team judgment interval' if a['team_judgment'] else ''}</span>",
                unsafe_allow_html=True)
            with st.expander("Why? trigger, values, papers", expanded=False):
                for f in result["findings"]:
                    if f["rule_id"] in a["rule_ids"]:
                        st.code(f"{f['rule_id']}: {f['trigger']}", language=None)
                        st.caption("values: " + ", ".join(f"{k}={v}" for k, v in f["values"].items()))
                for rid in a["rule_ids"]:
                    for pp in papers.get(rid, [])[:3]:
                        link = pp["pubmed_url"] or pp["doi_url"]
                        st.markdown(f"- [{pp['first_author']} {pp['year']}, {pp['journal']}]({link}): {pp['key_finding']}")
        if not result["actions"]:
            st.success("No rule fired for this panel.")

    st.divider()
    st.markdown("**Screening criteria: ADA vs USPSTF 2021**")
    c1, c2, c3 = st.columns(3)
    for col, v in zip((c1, c2), cmp_["verdicts"]):
        icon = "✅ would screen" if v["would_screen"] else "⛔ would not screen"
        col.metric(v["criteria_id"], icon)
        col.caption(f"`{v['expr']}`")
        if v["missed_dysglycemia"]:
            col.error("Labs are in the " + cmp_["lab_status"].replace("_", " ") + ": this criterion would have missed them.")
    c3.metric("Labs", cmp_["lab_status"].replace("_", " "))
    if cmp_["guidelines_disagree"]:
        c3.warning("The two guidelines disagree for this person.")

# ---------------------------------------------------------------- patient
with patient:
    st.markdown("### Your results, in plain language")
    st.caption("This is not a diagnosis. Bring this list to your doctor.")
    if not result["actions"]:
        st.success("Nothing here needs follow-up based on these results.")
    for a in result["actions"]:
        icon = {"urgent": "🔴", "high": "🟠", "moderate": "🟡", "routine": "🟢"}[a["priority"]]
        st.markdown(f"{icon} **By {date.fromisoformat(a['due_date']).strftime('%b %d, %Y')}:** {a['patient_text']}")

    if result["actions"]:
        st.markdown("#### Retest calendar")
        cal = pd.DataFrame([{"due": a["due_date"], "what": a["patient_text"].split(".")[0][:70],
                             "priority": a["priority"], "days": a["retest_days"]} for a in result["actions"]])
        cal["due"] = pd.to_datetime(cal["due"])
        start = pd.DataFrame({"due": [pd.to_datetime(panel["panel_date"])]})
        dots = alt.Chart(cal).mark_circle(size=220, opacity=1).encode(
            x=alt.X("due:T", title=None, axis=alt.Axis(format="%b %Y")),
            y=alt.Y("what:N", title=None, sort=alt.EncodingSortField("due"), axis=alt.Axis(labelLimit=420)),
            color=alt.Color("priority:N", scale=alt.Scale(domain=list(PRIORITY_STYLE),
                                                          range=[c for c, _ in PRIORITY_STYLE.values()]),
                            legend=alt.Legend(orient="top", title=None)),
            tooltip=[alt.Tooltip("due:T", format="%b %d, %Y"), "what", "days"])
        today = alt.Chart(start).mark_rule(strokeDash=[4, 4], color="#98a2b3").encode(x="due:T")
        st.altair_chart((today + dots).properties(height=60 + 45 * len(cal)), width="stretch")
        st.caption("Dashed line = date of this blood test.")

    st.markdown("#### Questions to ask your doctor")
    qs = []
    ids = {r for a in result["actions"] for r in a["rule_ids"]}
    if ids & {"DM_RANGE_BOTH", "DM_RANGE_A1C", "DM_RANGE_FPG", "DM_DISCORDANT"}:
        qs.append("Should I repeat this test, and when? What would a second result above the threshold mean?")
    if ids & {"PRE_A1C", "PRE_FPG", "METSYN"}:
        qs.append("Is there a lifestyle or diabetes prevention program near me or online?")
    if "PRE_METFORMIN" in ids:
        qs.append("Would metformin for prevention make sense for me?")
    if ids & {"DM_A1C_ABOVE_GOAL", "DM_A1C_INDIVIDUALIZE"}:
        qs.append("What is my personal HbA1c goal, and should my treatment change?")
    if ids & {"DM_UACR", "DM_EGFR", "DM_KIDNEY_ANNUAL"}:
        qs.append("How are my kidneys doing, and what can protect them?")
    if ids & {"DM_STATIN_START", "DM_STATIN_INTENSIFY", "DM_LIPID_ANNUAL"}:
        qs.append("Do I need cholesterol treatment, or a change to it?")
    if "DM_BP" in ids:
        qs.append("Is my blood pressure where it should be? Should I check it at home?")
    if "GLY_SAFETY" in ids:
        qs.append("My result was very high: how soon should I be seen?")
    for q in qs or ["When should I have my next check-up?"]:
        st.markdown(f"- {q}")

# ---------------------------------------------------------------- grader
with grader_tab:
    st.markdown("### Grade a clinician's follow-up plan against the guideline plan")
    plans_dir = REPO / "gold_set" / "clinician_plans"
    examples = {p.stem: p for p in sorted(plans_dir.glob("*.txt"))} if plans_dir.exists() else {}
    have_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    st.caption("LLM extraction: " + ("live (ANTHROPIC_API_KEY set)" if have_key
               else "offline. Example plans use hand labels; set ANTHROPIC_API_KEY to grade new text."))

    def run_grade(text: str, label_stem: str | None):
        lab = plans_dir / f"{label_stem}.labels.json" if label_stem else None
        if not have_key and lab is not None and lab.exists():
            return grade(panel, extracted={"actions": json.loads(lab.read_text())["actions"]})
        return grade(panel, plan_text=text)

    def show_grade(g: dict, text: str):
        s = g["summary"]
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Score", f"{s['score']:.0%}")
        m2.metric("Matched", s["matched"])
        m3.metric("Missed", s["missed"])
        m4.metric("Wrong interval", s["interval_mismatch"])
        m5.metric("Extra", s["extra"])
        st.markdown(("✅" if g["top_priority_match"] else "⚠️") + " **Top priority:** clinician's first item "
                    + ("matches" if g["top_priority_match"] else "does not match") + " the guideline's top tier ("
                    + ", ".join(g["reference_top_rule_ids"]) + ").")
        st.text_area("Clinician plan", text, height=110, disabled=True, key=f"txt_{hash(text)}")
        for it in g["items"]:
            col, lbl = STATUS_STYLE[it["status"]]
            ref = it.get("reference_action") or ""
            cl = it.get("source_text") or "—"
            cit = it.get("citation") or {}
            interval = ""
            if it.get("reference_interval_days") is not None:
                interval = f"guideline {it['reference_interval_days']} d"
                if it.get("clinician_interval_days") is not None:
                    interval += f" · clinician {it['clinician_interval_days']} d"
            st.markdown(
                f"{badge(lbl, col)} &nbsp; <b>{it.get('rule_id') or it.get('action_type')}</b> "
                f"<span style='color:#667085'>{interval}</span><br>"
                f"<span style='font-size:0.9rem'>Guideline: {ref or '—'}<br>Clinician: <i>“{cl}”</i><br>"
                f"<span style='color:#475467'>{it['note']}"
                f"{(' · ' + cit.get('source', '') + ' ' + cit.get('section', '')) if cit else ''}</span></span>",
                unsafe_allow_html=True)

    if choice != "patient_c":
        st.info("The example clinician plans are written for Patient C. Pick Patient C in the sidebar, or paste a plan below.")
    if examples and choice == "patient_c":
        cols = st.columns(len(examples))
        for col, (stem, path) in zip(cols, examples.items()):
            with col:
                st.markdown(f"**{stem.replace('patient_c_', '').replace('_', ' ')}**")
                text = path.read_text().strip()
                try:
                    show_grade(run_grade(text, stem), text)
                except GraderError as e:
                    st.error(str(e))
    st.divider()
    custom = st.text_area("Or paste any clinician plan for the selected patient", height=100,
                          placeholder="e.g. Recheck A1c in 6 months. Start home BP log.")
    if st.button("Grade this plan", disabled=not custom.strip()):
        try:
            show_grade(run_grade(custom, None), custom)
        except GraderError as e:
            st.error(f"{e}")

# ---------------------------------------------------------------- results
with results_tab:
    res = REPO / "ml" / "results"
    st.markdown("### What NHANES 2017–March 2020 shows (survey-weighted)")
    try:
        e2 = json.loads((res / "e2_undiagnosed.json").read_text())["prediabetes_a1c"]
        e3 = json.loads((res / "e3_a1c_goals.json").read_text())
        e1 = json.loads((res / "e1_metrics.json").read_text())["results"]["age_under_35"]
        k1, k2, k3 = st.columns(3)
        k1.metric("Prediabetes-range A1c, never told", f"{e2['estimate']:.0%}",
                  help=f"95% CI {e2['ci95'][0]:.1%}–{e2['ci95'][1]:.1%}, n={e2['n_unweighted']}")
        ng = e3["no_goal_or_dont_know"]
        k2.metric("Diagnosed diabetes: no A1c goal or don't know", f"{ng['estimate']:.0%}",
                  help=f"95% CI {ng['ci95'][0]:.1%}–{ng['ci95'][1]:.1%}")
        k3.metric("Under 35 with dysglycemia: caught by ADA vs USPSTF",
                  f"{e1['ADA']['weighted']['sensitivity']:.0%} vs {e1['USPSTF']['weighted']['sensitivity']:.0%}")
    except FileNotFoundError:
        st.caption("Run the ml/ scripts to populate results.")
    for img, cap in [("e1_comparison.png", "E1: who gets screened"), ("e3_a1c_goals.png", "E3: A1c goals given"),
                     ("e1_tree.png", "E1: the decision tree (non-glycemic features only)")]:
        if (res / img).exists():
            st.image(str(res / img), caption=cap, width="stretch")
