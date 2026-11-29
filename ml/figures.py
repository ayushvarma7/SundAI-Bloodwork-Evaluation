"""Presentation figures. Run after build_nhanes_diabetes.py, e2_undiagnosed.py and e1_validation.py.

  cd ml && python figures.py   -> ml/results/fig1..fig6_*.png

1 E2: share never told, with 95% CIs
2 E1: every outer CV fold as a dot, mean +/- SD, overall and under 35
3 E1: tree ROC per fold with ADA / USPSTF operating points
4 E1: screening trade-off (share screened vs share of cases found)
5 Synthetic trajectories: share of patients for whom each rule fires, scenario x visit
6 NHANES: survey-weighted share of US adults for whom each rule fires
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from sklearn.metrics import roc_curve  # noqa: E402
from sklearn.model_selection import StratifiedGroupKFold  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "backend"))
from e1_tree import FEATURES, guideline_verdicts  # noqa: E402
from e1_validation import SEED, fit, hill_heldout, load  # noqa: E402
from app.guideline.engine import plan  # noqa: E402
from app.guideline.rules import load_rules  # noqa: E402

RES = REPO / "ml" / "results"
# reference categorical palette, fixed order (blue, orange, aqua, ... violet) + text inks
BLUE, ORANGE, AQUA, VIOLET = "#257de0", "#f47230", "#00b894", "#6a4ce2"
TEXT, TEXT2, GRID, MUTED = "#191919", "#666666", "#e6e6e6", "#b4b4b4"
plt.rcParams.update({"font.size": 10, "axes.edgecolor": TEXT2, "axes.labelcolor": TEXT, "xtick.color": TEXT2,
                     "ytick.color": TEXT2, "axes.titlecolor": TEXT, "axes.titlelocation": "left", "axes.titlesize": 11})


def style(ax, grid="y"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    if grid:
        ax.grid(axis=grid, color=GRID, zorder=0)
    ax.tick_params(length=0)


def save(fig, name, note=None):
    if note:
        fig.text(0.01, -0.02, note, fontsize=7.5, color=TEXT2, ha="left", va="top")
    fig.savefig(RES / name, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("wrote", name)


# ---------------------------------------------------------------- 1. never told
def fig1():
    e2 = json.loads((RES / "e2_undiagnosed.json").read_text())
    rows = [("Prediabetes-range HbA1c (5.7–6.4%)", e2["prediabetes_a1c"]),
            ("Prediabetes-range fasting glucose (100–125)", e2["prediabetes_fpg"]),
            ("Diabetes-range HbA1c (≥ 6.5%): no diagnosis", e2["diabetes_range_a1c"])]
    fig, ax = plt.subplots(figsize=(8, 2.8))
    for i, (lab, r) in enumerate(rows):
        y = len(rows) - 1 - i
        ax.barh(y, r["estimate"], height=0.55, color=BLUE if i < 2 else ORANGE, zorder=3)
        ax.errorbar(r["estimate"], y, xerr=[[r["estimate"] - r["ci95"][0]], [r["ci95"][1] - r["estimate"]]],
                    fmt="none", ecolor=TEXT2, capsize=3, zorder=4)
        ax.text(r["ci95"][1] + 0.015, y, f"{r['estimate']:.1%}  (95% CI {r['ci95'][0]:.1%}–{r['ci95'][1]:.1%}, n={r['n_unweighted']:,})",
                va="center", fontsize=8.5, color=TEXT)
    ax.set_yticks(range(len(rows)), [r[0] for r in rows][::-1])
    ax.set_xlim(0, 1.25)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}" if v <= 1 else "")
    ax.set_title("Most US adults with abnormal glucose labs were never told")
    style(ax, "x")
    save(fig, "fig1_never_told.png", "NHANES 2017–March 2020, survey-weighted, Taylor-linearized 95% CIs. Single blood draw: lab-defined, not diagnosed.")


# ---------------------------------------------------------------- 2-4. cross-validation
def cv_runs():
    """Re-run the outer folds of e1_validation (same seed, data and chosen settings) and keep predictions."""
    val = json.loads((RES / "e1_validation.json").read_text())
    df = load()
    df = df[~df["SEQN"].astype(int).isin(hill_heldout())].copy()
    df = df.join(guideline_verdicts(df))
    outer = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED + 1)
    runs = []
    for f, (tr, te) in enumerate(outer.split(df, df["y"], df["cluster"])):
        train, test = df.iloc[tr], df.iloc[te].copy()
        m = fit(train, tuple(val["design"]["chosen_params_per_fold"][f]))
        test["prob"] = m.predict_proba(test[FEATURES])[:, 1]
        test["TREE"] = m.predict(test[FEATURES])
        tr35 = train[train["age"] < 35]
        m35 = fit(tr35, tuple(val["design"]["chosen_params_under35_per_fold"][f]))
        u = test["age"] < 35
        test.loc[u, "prob35"] = m35.predict_proba(test.loc[u, FEATURES])[:, 1]
        test.loc[u, "TREE_U35"] = m35.predict(test.loc[u, FEATURES])
        runs.append(test)
    return val, runs


def wmetric(sub, col):
    w, y, p = sub["WTMECPRP"].to_numpy(), sub["y"].to_numpy(), sub[col].astype(int).to_numpy()
    tp, fn = w[(p == 1) & (y == 1)].sum(), w[(p == 0) & (y == 1)].sum()
    tn, fp = w[(p == 0) & (y == 0)].sum(), w[(p == 1) & (y == 0)].sum()
    return {"sens": tp / (tp + fn), "spec": tn / (tn + fp), "screen": (tp + fp) / w.sum()}


def fig2(val, runs):
    groups = {"All adults without a diagnosis": [("TREE", "Tree", BLUE), ("ADA", "ADA", ORANGE), ("USPSTF", "USPSTF", AQUA)],
              "Adults under 35": [("TREE", "All-ages tree", BLUE), ("TREE_U35", "Under-35 tree", VIOLET),
                                  ("ADA", "ADA", ORANGE), ("USPSTF", "USPSTF", AQUA)]}
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.3), sharey=True)
    for ax, (title, models) in zip(axes, groups.items()):
        sub_of = (lambda t: t) if title.startswith("All") else (lambda t: t[t["age"] < 35])
        for mi, metric in enumerate(("sens", "spec")):
            for k, (col, label, color) in enumerate(models):
                x = mi * (len(models) + 1.2) + k
                vals = [wmetric(sub_of(t), col)[metric] for t in runs]
                ax.scatter([x] * len(vals), vals, s=22, color=color, alpha=0.55, zorder=3, edgecolor="white", linewidth=0.6)
                m, s = np.mean(vals), np.std(vals, ddof=1)
                ax.errorbar(x + 0.28, m, yerr=s, fmt="o", color=color, ms=6, capsize=3, zorder=4, label=label if mi == 0 else None)
                ax.text(x + 0.42, m, f"{m:.2f}", va="center", fontsize=7.5, color=TEXT2)
        n = len(models)
        ax.set_xticks([(n - 1) / 2, n + 1.2 + (n - 1) / 2], ["Sensitivity", "Specificity"])
        ax.set_ylim(-0.05, 1.08)
        ax.set_title(title)
        style(ax)
        ax.legend(frameon=False, fontsize=8, loc="lower left", bbox_to_anchor=(0, 1.06), ncol=4, borderaxespad=0)
        ax.set_title(title, pad=30)
    fig.suptitle("Every cross-validation fold: dots = folds, marker = mean ± SD", x=0.01, y=1.09, ha="left", fontsize=12, color=TEXT)
    save(fig, "fig2_cv_folds.png", "Nested 5-fold CV grouped by NHANES sampling cluster; lab-to-action hill held-out people excluded; survey-weighted.")


def fig3(val, runs):
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.6))
    for ax, (title, under) in zip(axes, [("All adults without a diagnosis", False), ("Adults under 35", True)]):
        grid = np.linspace(0, 1, 101)
        for prob, color, label in ([("prob", BLUE, "All-ages tree")] + ([("prob35", VIOLET, "Under-35 tree")] if under else [])):
            tprs = []
            for t in runs:
                s = t[t["age"] < 35] if under else t
                fpr, tpr, _ = roc_curve(s["y"], s[prob], sample_weight=s["WTMECPRP"])
                ax.plot(fpr, tpr, color=color, alpha=0.25, lw=1)
                tprs.append(np.interp(grid, fpr, tpr))
            auc = val["results"]["TREE_U35" if prob == "prob35" else "TREE"]["under_35" if under else "overall"]["auroc"]
            ax.plot(grid, np.mean(tprs, axis=0), color=color, lw=2, label=f"{label} (AUROC {auc['mean']:.2f} ± {auc['sd']:.2f})")
        for col, color, label in (("ADA", ORANGE, "ADA criteria"), ("USPSTF", AQUA, "USPSTF 2021")):
            pts = [wmetric(t[t["age"] < 35] if under else t, col) for t in runs]
            ax.scatter([1 - p["spec"] for p in pts], [p["sens"] for p in pts], color=color, s=34, zorder=4,
                       edgecolor="white", linewidth=0.8, label=label)
        ax.plot([0, 1], [0, 1], color=MUTED, lw=1, ls="--", zorder=1)
        ax.set_xlim(-0.02, 1.02); ax.set_ylim(-0.02, 1.02)
        ax.set_xlabel("1 − specificity (people without dysglycemia flagged)")
        ax.set_ylabel("Sensitivity (dysglycemia flagged)")
        ax.set_title(title)
        style(ax, "both")
        ax.legend(frameon=False, fontsize=7.5, loc="lower right")
    save(fig, "fig3_roc.png", "Thin lines: each outer fold; thick line: mean ROC. ADA / USPSTF are fixed rules, so each fold is one point.")


def fig4(val, runs):
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), sharey=True)
    for ax, (title, under) in zip(axes, [("All adults without a diagnosis", False), ("Adults under 35", True)]):
        models = [("TREE", BLUE, "All-ages tree"), ("ADA", ORANGE, "ADA"), ("USPSTF", AQUA, "USPSTF")]
        if under:
            models.insert(1, ("TREE_U35", VIOLET, "Under-35 tree"))
        for col, color, label in models:
            pts = [wmetric(t[t["age"] < 35] if under else t, col) for t in runs]
            xs, ys = [p["screen"] for p in pts], [p["sens"] for p in pts]
            ax.errorbar(np.mean(xs), np.mean(ys), xerr=np.std(xs, ddof=1), yerr=np.std(ys, ddof=1), fmt="o", ms=8,
                        color=color, capsize=3, zorder=4)
            off = (10, 10) if np.mean(xs) < 0.05 or (under and col == "TREE") else (-10, 12)
            ax.annotate(label, (np.mean(xs), np.mean(ys)), xytext=off, textcoords="offset points", fontsize=8.5, color=TEXT,
                        ha="left" if off[0] > 0 else "right")
        ax.plot([0, 1], [0, 1], color=MUTED, lw=1, ls="--", zorder=1)
        ax.text(0.97, 0.90, "random screening", rotation=38, fontsize=7.5, color=TEXT2, ha="right", va="top")
        ax.set_xlim(-0.03, 1.0); ax.set_ylim(-0.03, 1.05)
        ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}"); ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
        ax.set_xlabel("Share of people screened")
        if not under:
            ax.set_ylabel("Share of dysglycemia found")
        ax.set_title(title)
        style(ax, "both")
    save(fig, "fig4_tradeoff.png", "Up and left is better: more cases found while screening fewer people. Mean ± SD across 5 cluster-grouped folds.")


# ---------------------------------------------------------------- 5. synthetic trajectories
def case_panel(c):
    p, meds = c["patient"], " ".join(c["patient"].get("medications", [])).lower()
    return {"panel_date": c["panel_date"], "age": int(round(p["age"])), "sex": p["sex"], "race_eth": p.get("race_ethnicity"),
            "bmi": p.get("bmi"), "sbp": [p["sbp"]] if p.get("sbp") is not None else [], "dbp": [p["dbp"]] if p.get("dbp") is not None else [],
            "has_diabetes": bool(p["has_diabetes"]), "on_statin": "statin" in meds, "on_insulin": "insulin" in meds,
            "on_sulfonylurea": any(s in meds for s in ("glipizide", "glyburide", "glimepiride", "gliclazide")),
            "labs": {l["name"]: l["value"] for l in c["labs"]}}


def fig5():
    cases = json.loads((REPO / "data" / "synthetic" / "patients.json").read_text())["cases"]
    scen = json.loads((REPO / "data" / "synthetic" / "scenarios.json").read_text())
    order = [s["id"] for s in scen]
    titles = {s["id"]: s["title"] for s in scen}
    fired = {}
    for c in cases:
        ids = {f["rule_id"] for f in plan(case_panel(c))["findings"]}
        fired.setdefault((c["scenario"], c["visit"]), []).append(ids)
    rule_order = [r.rule_id for r in load_rules()]
    used = [r for r in rule_order if any(r in s for v in fired.values() for s in v)]
    cols = [(s, v) for s in order for v in (1, 2, 3, 4)]
    M = np.array([[np.mean([r in s for s in fired[c]]) for c in cols] for r in used])
    fig, ax = plt.subplots(figsize=(14, 0.32 * len(used) + 2.4))
    cmap = LinearSegmentedColormap.from_list("seq", ["#f4f8fd", "#9cc4f0", BLUE, "#0b3f80"])
    im = ax.imshow(M, aspect="auto", cmap=cmap, vmin=0, vmax=1)
    ax.set_yticks(range(len(used)), used, fontsize=7.5, family="monospace")
    ax.set_xticks(range(len(cols)), [str(v) for _, v in cols], fontsize=7)
    for i in range(1, len(order)):
        ax.axvline(i * 4 - 0.5, color="white", lw=2)
    short = {"normal_pre_dm": "Normal → pre\n→ diabetes", "normal_dm_rapid": "Normal →\ndiabetes (fast)", "pre_dm": "Prediabetes\n→ diabetes",
             "severe_to_controlled": "Severe →\ncontrolled", "new_onset_severe": "New-onset\nsevere", "controlled_to_uncontrolled": "Controlled\n→ worse",
             "relapse_recovery": "Relapse →\nrecovery", "pre_to_normal": "Prediabetes\n→ normal", "dm_kidney_progression": "Kidney\nprogression",
             "overtreated_elderly": "Overtreated\nolder adult", "stable_normal": "Stable\nnormal", "stable_pre": "Stable\nprediabetes"}
    for i, sc in enumerate(order):
        ax.text(i * 4 + 1.5, len(used) - 0.5 + 0.9, short.get(sc, titles[sc]), ha="center", va="top", fontsize=7.5, color=TEXT)
    ax.set_xlabel("")
    fig.text(0.5, 0.0, "Visit 1–4 within each scenario", ha="center", fontsize=8.5, color=TEXT2)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.015, pad=0.01)
    cb.set_label("Share of the 8 patients", fontsize=8)
    cb.ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set_title("Which rules fire as patients move through 12 scenarios (96 synthetic patients × 4 visits)", pad=10)
    save(fig, "fig5_synthetic_trajectories.png", "Synthetic data (data/synthetic), evaluated by the guideline rule engine (rules/rule_table.csv).")


# ---------------------------------------------------------------- 6. NHANES rule frequency
MISSING_TEST_RULES = {"DM_KIDNEY_ANNUAL", "DM_LIPID_ANNUAL", "DM_A1C_MISSING", "SCREEN_ORDER"}


def fig6():
    df = pd.read_csv(REPO / "data" / "nhanes_diabetes_2017_2020.csv")
    extra = pd.read_parquet(REPO / "data" / "processed" / "nhanes_dm.parquet")[
        ["SEQN", "ast_u_l", "alt_u_l", "platelets_k_ul", "hemoglobin_g_dl", "rx_insulin", "taking_insulin"]]
    df = df.merge(extra, on="SEQN", how="left")
    lab_cols = {"hba1c": "LBXGH", "fasting_glucose": "LBXGLU", "ldl_c": "ldl_c", "hdl_c": "hdl_c", "triglycerides": "triglycerides",
                "total_cholesterol": "total_cholesterol", "uacr": "uacr", "creatinine": "creatinine", "ast": "ast_u_l",
                "alt": "alt_u_l", "platelets": "platelets_k_ul", "hemoglobin": "hemoglobin_g_dl"}
    race = {6: "nh_asian", 3: "nh_white", 4: "nh_black", 1: "mexican_american", 2: "other_hispanic"}
    rows = []
    for r in df.itertuples(index=False):
        g = r._asdict()
        labs = {k: float(g[v]) for k, v in lab_cols.items() if pd.notna(g[v])}
        panel = {"panel_date": "2020-01-01", "age": int(min(g["age"], 120)), "sex": g["sex"], "race_eth": race.get(g["race_eth"], "other"),
                 "bmi": None if pd.isna(g["bmi"]) else float(g["bmi"]), "waist_cm": None if pd.isna(g["waist_cm"]) else float(g["waist_cm"]),
                 "sbp": [] if pd.isna(g["sbp"]) else [float(g["sbp"])], "dbp": [] if pd.isna(g["dbp"]) else [float(g["dbp"])],
                 "has_diabetes": bool(g["has_diabetes"]), "on_statin": bool(g["on_statin"]),
                 "on_insulin": bool((g["rx_insulin"] == 1) or (g["taking_insulin"] == 1)),
                 "family_hx_diabetes": g["family_hx_diabetes"] == 1, "cvd_history": g["cvd_history"] == 1,
                 "smoker": g["smoker"] == 1, "htn_history": g["htn_history"] == 1, "labs": labs}
        rows.append({f["rule_id"] for f in plan(panel)["findings"]})
    w = df["WTMECPRP"].to_numpy()
    dx = df["has_diabetes"].to_numpy() == 1
    rules = [x for x in load_rules() if x.rule_id not in MISSING_TEST_RULES]
    data = []
    for x in rules:
        hit = np.array([x.rule_id in s for s in rows])
        mask = dx if x.pathway == "B" else (~dx if x.pathway == "A" else np.ones_like(dx))
        share = (w * (hit & mask)).sum() / (w * mask).sum()
        data.append((x.rule_id, x.pathway, share))
    data = [d for d in data if d[2] > 0]
    data.sort(key=lambda d: d[2])
    color = {"A": BLUE, "B": ORANGE, "any": AQUA}
    fig, ax = plt.subplots(figsize=(8.5, 0.28 * len(data) + 1.6))
    ax.barh(range(len(data)), [d[2] for d in data], color=[color[d[1]] for d in data], height=0.68, zorder=3)
    for i, d in enumerate(data):
        ax.text(d[2] + 0.005, i, f"{d[2]:.1%}", va="center", fontsize=7.5, color=TEXT)
    ax.set_yticks(range(len(data)), [d[0] for d in data], fontsize=7.5, family="monospace")
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set_xlim(0, max(d[2] for d in data) * 1.15)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=BLUE, label="Screening rules (share of adults without diabetes)"),
                       Patch(color=ORANGE, label="Monitoring rules (share of adults with diagnosed diabetes)"),
                       Patch(color=AQUA, label="Any pathway (share of all adults)")], frameon=False, fontsize=7.5, loc="lower right")
    ax.set_title("How often each rule would fire for US adults")
    style(ax, "x")
    save(fig, "fig6_rule_frequency_nhanes.png",
         "NHANES 2017–March 2020, survey-weighted (WTMECPRP), one panel per adult. 'Missing test' rules are left out: NHANES measured some labs only in subsamples.")


if __name__ == "__main__":
    RES.mkdir(parents=True, exist_ok=True)
    fig1()
    val, runs = cv_runs()
    fig2(val, runs)
    fig3(val, runs)
    fig4(val, runs)
    fig5()
    fig6()
