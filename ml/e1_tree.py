"""E1: "Who should get tested?" A shallow decision tree on NON-glycemic features vs the ADA and USPSTF 2021
screening criteria, scored against lab-defined dysglycemia (A1c >= 5.7 or fasting glucose >= 100).

- Population: adults with no diabetes diagnosis (DIQ010 != 1) and at least one glycemic lab.
- The tree never sees LBXGH or LBXGLU (asserted).
- ADA / USPSTF verdicts come from rules/screening_criteria.csv through the backend evaluator, so the
  numbers here use exactly the criteria the app shows.
- Metrics on a held-out 30% test split, unweighted and survey-weighted (WTMECPRP); overall and age < 35.
Not modeled (ADA risk factors): physical inactivity, PCOS, prior GDM.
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
from sklearn.metrics import cohen_kappa_score  # noqa: E402
from sklearn.model_selection import train_test_split  # noqa: E402
from sklearn.tree import DecisionTreeClassifier, export_text, plot_tree  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
from app.guideline.normalizer import normalize  # noqa: E402
from app.guideline.rules import load_screening_criteria  # noqa: E402
from app.guideline.safe_expr import evaluate  # noqa: E402

DATA = REPO / "data" / "nhanes_diabetes_2017_2020.csv"
RES = REPO / "ml" / "results"
SEED = 20261129
FEATURES = ["age", "bmi", "waist_cm", "sbp", "dbp", "hdl_c", "male", "asian", "nh_black", "hispanic",
            "smoker", "family_hx_diabetes", "cvd_history", "htn_history"]
GLYCEMIC = {"LBXGH", "LBXGLU", "hba1c", "fasting_glucose"}

# colors: reference categorical slots 1-3 (validated all-pairs) + text inks
C_TREE, C_ADA, C_USPSTF = "#257de0", "#f47230", "#00b894"
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"


def guideline_verdicts(df: pd.DataFrame) -> pd.DataFrame:
    crit = load_screening_criteria()
    rows = []
    for r in df.itertuples(index=False):
        panel = {
            "panel_date": "2020-01-01", "age": int(min(r.age, 120)), "sex": r.sex, "has_diabetes": False,
            "race_eth": "nh_asian" if r.asian else "other",
            "family_hx_diabetes": r.family_hx_diabetes == 1, "cvd_history": r.cvd_history == 1,
            "htn_history": r.htn_history == 1, "smoker": r.smoker == 1,
            "labs": {k: v for k, v in {"hdl_c": r.hdl_c, "triglycerides": r.triglycerides}.items() if pd.notna(v)},
        }
        if pd.notna(r.bmi):
            panel["bmi"] = float(r.bmi)
        if pd.notna(r.sbp):
            panel["sbp"], panel["dbp"] = [float(r.sbp)], [float(r.dbp)]
        env, _ = normalize(panel)
        rows.append({c["criteria_id"]: bool(evaluate(c["expr"], env)) for c in crit})
    return pd.DataFrame(rows, index=df.index)


def metrics(y: np.ndarray, pred: np.ndarray, w: np.ndarray | None = None) -> dict:
    w = np.ones_like(y, dtype=float) if w is None else w
    tp = w[(pred == 1) & (y == 1)].sum()
    fn = w[(pred == 0) & (y == 1)].sum()
    tn = w[(pred == 0) & (y == 0)].sum()
    fp = w[(pred == 1) & (y == 0)].sum()
    n = w.sum()
    return {
        "sensitivity": round(tp / (tp + fn), 3) if tp + fn else None,
        "specificity": round(tn / (tn + fp), 3) if tn + fp else None,
        "yield": round(tp / (tp + fp), 3) if tp + fp else None,  # cases found per person screened (PPV)
        "screen_rate": round((tp + fp) / n, 3),
        "n": int(len(y)),
        "prevalence": round((tp + fn) / n, 3),
    }


def main() -> dict:
    df = pd.read_csv(DATA)
    df = df[(df["has_diabetes"] == 0) & df["lab_dysglycemia"].notna()].copy()
    df["male"] = (df["sex"] == "M").astype(int)
    df["nh_black"] = (df["race_eth"] == 4).astype(int)
    df["hispanic"] = df["race_eth"].isin([1, 2]).astype(int)
    df["age"] = df["age"].clip(upper=80)
    assert not GLYCEMIC & set(FEATURES), "tree must not see glycemic labs"
    y = df["lab_dysglycemia"].astype(int).to_numpy()

    idx_tr, idx_te = train_test_split(df.index, test_size=0.3, random_state=SEED, stratify=y)
    tree = DecisionTreeClassifier(max_depth=4, min_samples_leaf=50, class_weight="balanced", random_state=SEED)
    tree.fit(df.loc[idx_tr, FEATURES], df.loc[idx_tr, "lab_dysglycemia"].astype(int))

    te = df.loc[idx_te].copy()
    te["TREE"] = tree.predict(te[FEATURES])
    te = te.join(guideline_verdicts(te))
    yt = te["lab_dysglycemia"].astype(int).to_numpy()

    out: dict = {"population": "adults, no diabetes diagnosis, >=1 glycemic lab", "label": "A1c >= 5.7 or FPG >= 100",
                 "features": FEATURES, "n_train": len(idx_tr), "n_test": len(idx_te), "seed": SEED,
                 "tree": {"max_depth": 4, "min_samples_leaf": 50, "class_weight": "balanced"}, "results": {}}
    for name, mask in {"overall": np.ones(len(te), bool), "age_under_35": (te["age"] < 35).to_numpy()}.items():
        sub = te[mask]
        ys = yt[mask]
        block = {}
        for m in ("TREE", "ADA", "USPSTF"):
            p = sub[m].astype(int).to_numpy()
            block[m] = {"unweighted": metrics(ys, p), "weighted": metrics(ys, p, sub["WTMECPRP"].to_numpy())}
        block["kappa"] = {
            "TREE_vs_ADA": round(cohen_kappa_score(sub["TREE"], sub["ADA"]), 3),
            "TREE_vs_USPSTF": round(cohen_kappa_score(sub["TREE"], sub["USPSTF"]), 3),
            "ADA_vs_USPSTF": round(cohen_kappa_score(sub["ADA"], sub["USPSTF"]), 3),
        }
        out["results"][name] = block

    RES.mkdir(parents=True, exist_ok=True)
    (RES / "e1_metrics.json").write_text(json.dumps(out, indent=2))
    (RES / "e1_tree_rules.txt").write_text(export_text(tree, feature_names=FEATURES, decimals=1))

    # tree diagram
    fig, ax = plt.subplots(figsize=(22, 9), dpi=120)
    plot_tree(tree, feature_names=FEATURES, class_names=["normal", "dysglycemia"], filled=False, rounded=True,
              impurity=False, proportion=True, fontsize=8, ax=ax)
    ax.set_title("E1 decision tree (non-glycemic features only, depth 4)", color=TEXT, loc="left", fontsize=13)
    fig.savefig(RES / "e1_tree.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)

    # comparison chart: small multiples by population, grouped bars per metric
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), dpi=150, sharey=True)
    metrics_names = ["sensitivity", "specificity", "yield"]
    colors = {"TREE": C_TREE, "ADA": C_ADA, "USPSTF": C_USPSTF}
    for ax, (pop, title) in zip(axes, [("overall", "All adults (no diagnosis)"), ("age_under_35", "Adults under 35")]):
        x = np.arange(len(metrics_names))
        bw = 0.26
        for i, m in enumerate(("TREE", "ADA", "USPSTF")):
            raw = [out["results"][pop][m]["weighted"][k] for k in metrics_names]
            vals = [v or 0 for v in raw]
            bars = ax.bar(x + (i - 1) * bw, vals, bw - 0.03, color=colors[m],
                          label="Tree" if m == "TREE" else m, zorder=3)
            for b, v, r in zip(bars, vals, raw):
                ax.text(b.get_x() + b.get_width() / 2, v + 0.015, "n/a" if r is None else f"{v:.2f}",
                        ha="center", va="bottom", fontsize=7.5, color=TEXT2)
        ax.set_xticks(x, [s.title() for s in metrics_names], color=TEXT)
        ax.set_ylim(0, 1.08)
        ax.set_title(title, loc="left", color=TEXT, fontsize=11)
        ax.grid(axis="y", color=GRID, zorder=0)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.spines["bottom"].set_color(TEXT2)
        ax.tick_params(colors=TEXT2, length=0)
    axes[0].legend(frameon=False, loc="upper left", bbox_to_anchor=(0, -0.1), ncol=3, labelcolor=TEXT)
    fig.suptitle("Who gets screened: tree vs ADA vs USPSTF (survey-weighted, test set)", x=0.01, ha="left",
                 color=TEXT, fontsize=12)
    fig.text(0.01, -0.06, "Yield = share of people screened who have lab-defined dysglycemia (A1c ≥ 5.7% or FPG ≥ 100).",
             color=TEXT2, fontsize=8)
    fig.savefig(RES / "e1_comparison.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)

    for pop in ("overall", "age_under_35"):
        print(pop)
        for m in ("TREE", "ADA", "USPSTF"):
            r = out["results"][pop][m]["weighted"]
            print(f"  {m:7s} sens {r['sensitivity']}  spec {r['specificity']}  yield {r['yield']}  screened {r['screen_rate']}  (n={r['n']})")
        print("  kappa", out["results"][pop]["kappa"])
    return out


if __name__ == "__main__":
    main()
