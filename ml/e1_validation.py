"""E1 validation: nested, cluster-grouped cross-validation of the "who should get tested?" tree, with the
lab-to-action hill's held-out people excluded.

What it adds over e1_tree.py (single 70/30 random split, fixed settings):
- Hill compliance: the held-out SEQNs are regenerated exactly as lab-action-datasets/scripts/build_hill_splits.py
  does (adults with the core panel, sorted by SEQN, numpy default_rng(20261129) permutation, last 30%) and dropped
  from everything here, so a model trained this way may be submitted to the hill.
- Survey-design grouping: folds keep NHANES sampling clusters (stratum x PSU) together, so test people do not
  share a cluster with training people.
- Nested CV: inner 5-fold grid search picks max_depth / min_samples_leaf (balanced accuracy); outer 5 folds give
  mean +/- SD for sensitivity, specificity, yield and AUROC. ADA / USPSTF are scored on the same outer folds.
- Under-35 model: a tree trained only on adults under 35, tuned the same way, compared with ADA there.

Run: cd ml && python e1_validation.py   -> ml/results/e1_validation.json, ml/results/e1_validation.png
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
from sklearn.metrics import balanced_accuracy_score, roc_auc_score  # noqa: E402
from sklearn.model_selection import StratifiedGroupKFold  # noqa: E402
from sklearn.tree import DecisionTreeClassifier  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e1_tree import FEATURES, GLYCEMIC, guideline_verdicts, metrics  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data" / "nhanes_diabetes_2017_2020.csv"
BASE = REPO / "data" / "processed" / "nhanes_dm.parquet"
RES = REPO / "ml" / "results"
SEED = 20261129
GRID = [(d, leaf) for d in (2, 3, 4, 5, 6) for leaf in (25, 50, 100, 200)]
C_TREE, C_TREE35, C_ADA, C_USPSTF = "#257de0", "#6a4ce2", "#f47230", "#00b894"
TEXT, TEXT2, GRID_C = "#191919", "#666666", "#e6e6e6"


def hill_heldout() -> set[int]:
    """Replicates build_hill_splits.py: core-panel adults, file order (sorted by SEQN), rng permutation, last 30%."""
    df = pd.read_parquet(BASE)
    core = df[df["has_core_panel"]].sort_values("SEQN")
    perm = core.iloc[np.random.default_rng(SEED).permutation(len(core))].reset_index(drop=True)
    n_train = int(round(len(perm) * 0.70))
    return set(perm["SEQN"].iloc[n_train:].astype(int))


def load() -> pd.DataFrame:
    df = pd.read_csv(DATA)
    df = df[(df["has_diabetes"] == 0) & df["lab_dysglycemia"].notna()].copy()
    df["male"] = (df["sex"] == "M").astype(int)
    df["nh_black"] = (df["race_eth"] == 4).astype(int)
    df["hispanic"] = df["race_eth"].isin([1, 2]).astype(int)
    df["age"] = df["age"].clip(upper=80)
    df["y"] = df["lab_dysglycemia"].astype(int)
    df["cluster"] = (df["SDMVSTRA"].astype(int) * 10 + df["SDMVPSU"].astype(int))
    assert not GLYCEMIC & set(FEATURES)
    return df


def tune(train: pd.DataFrame) -> tuple[tuple[int, int], float]:
    """Inner 5-fold grouped CV grid search on balanced accuracy."""
    inner = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED)
    splits = list(inner.split(train, train["y"], train["cluster"]))
    best, best_s = None, -1.0
    for d, leaf in GRID:
        scores = []
        for tr, va in splits:
            m = DecisionTreeClassifier(max_depth=d, min_samples_leaf=leaf, class_weight="balanced", random_state=SEED)
            m.fit(train.iloc[tr][FEATURES], train.iloc[tr]["y"])
            scores.append(balanced_accuracy_score(train.iloc[va]["y"], m.predict(train.iloc[va][FEATURES])))
        s = float(np.mean(scores))
        if s > best_s:
            best, best_s = (d, leaf), s
    return best, best_s


def fit(train, params):
    m = DecisionTreeClassifier(max_depth=params[0], min_samples_leaf=params[1], class_weight="balanced", random_state=SEED)
    return m.fit(train[FEATURES], train["y"])


def score(sub: pd.DataFrame, pred: np.ndarray, prob: np.ndarray | None = None) -> dict:
    m = metrics(sub["y"].to_numpy(), pred.astype(int), sub["WTMECPRP"].to_numpy())
    if prob is not None and sub["y"].nunique() == 2:
        m["auroc"] = round(float(roc_auc_score(sub["y"], prob, sample_weight=sub["WTMECPRP"])), 3)
    return m


def summarize(folds: list[dict]) -> dict:
    out = {}
    for k in ("sensitivity", "specificity", "yield", "screen_rate", "auroc"):
        vals = [f[k] for f in folds if f.get(k) is not None]
        if vals:
            out[k] = {"mean": round(float(np.mean(vals)), 3), "sd": round(float(np.std(vals, ddof=1)), 3) if len(vals) > 1 else 0.0,
                      "min": round(float(min(vals)), 3), "max": round(float(max(vals)), 3), "n_folds": len(vals)}
    return out


def main() -> dict:
    df = load()
    held = hill_heldout()
    n0 = len(df)
    df = df[~df["SEQN"].astype(int).isin(held)].copy()
    print(f"E1 population {n0:,} -> {len(df):,} after dropping {n0 - len(df):,} hill held-out people "
          f"({len(held):,} held out in total); {df['cluster'].nunique()} survey clusters")
    verdicts = guideline_verdicts(df)
    df = df.join(verdicts)

    outer = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED + 1)
    rec = {k: {"overall": [], "under_35": []} for k in ("TREE", "ADA", "USPSTF")}
    rec["TREE_U35"] = {"under_35": []}
    chosen, chosen35, inner_scores = [], [], []
    for f, (tr, te) in enumerate(outer.split(df, df["y"], df["cluster"]), 1):
        train, test = df.iloc[tr], df.iloc[te]
        assert not set(train["cluster"]) & set(test["cluster"])
        params, s = tune(train)
        chosen.append(params); inner_scores.append(s)
        model = fit(train, params)
        pred, prob = model.predict(test[FEATURES]), model.predict_proba(test[FEATURES])[:, 1]
        u = (test["age"] < 35).to_numpy()
        for name, mask in (("overall", np.ones(len(test), bool)), ("under_35", u)):
            sub = test[mask]
            rec["TREE"][name].append(score(sub, pred[mask], prob[mask]))
            rec["ADA"][name].append(score(sub, sub["ADA"].astype(int).to_numpy()))
            rec["USPSTF"][name].append(score(sub, sub["USPSTF"].astype(int).to_numpy()))
        tr35 = train[train["age"] < 35]
        p35, _ = tune(tr35)
        chosen35.append(p35)
        m35 = fit(tr35, p35)
        te35 = test[u]
        rec["TREE_U35"]["under_35"].append(score(te35, m35.predict(te35[FEATURES]), m35.predict_proba(te35[FEATURES])[:, 1]))
        print(f"  fold {f}: train {len(train):,} / test {len(test):,} (under 35: {u.sum()}) · tree depth {params[0]}, leaf {params[1]} "
              f"· under-35 tree depth {p35[0]}, leaf {p35[1]}")

    out = {
        "design": {"cv": "nested: outer 5-fold, inner 5-fold grid search (balanced accuracy)",
                   "grouping": "NHANES sampling cluster (SDMVSTRA x SDMVPSU); no cluster in both train and test",
                   "hill_heldout_excluded": len(held), "population_after_exclusion": len(df),
                   "hill_split_note": "held-out SEQNs regenerated from build_hill_splits.py (seed 20261129) on the same "
                                      "core-panel table in SEQN order; matches the script's 8,209 / 2,463 counts",
                   "grid": GRID, "chosen_params_per_fold": chosen, "chosen_params_under35_per_fold": chosen35,
                   "inner_cv_balanced_accuracy": [round(x, 3) for x in inner_scores],
                   "metrics": "survey-weighted (WTMECPRP) on each outer test fold; mean +/- SD across folds"},
        "results": {m: {pop: summarize(v) for pop, v in d.items()} for m, d in rec.items()},
    }
    RES.mkdir(parents=True, exist_ok=True)
    (RES / "e1_validation.json").write_text(json.dumps(out, indent=2))

    # chart: sensitivity and specificity, mean +/- SD across outer folds
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), dpi=150, sharey=True)
    for ax, pop, title in [(axes[0], "overall", "All adults without a diagnosis"), (axes[1], "under_35", "Adults under 35")]:
        models = [("TREE", "Tree", C_TREE), ("ADA", "ADA", C_ADA), ("USPSTF", "USPSTF", C_USPSTF)]
        if pop == "under_35":
            models.insert(1, ("TREE_U35", "Under-35 tree", C_TREE35))
        x = np.arange(2)
        bw = 0.8 / len(models)
        for i, (k, label, col) in enumerate(models):
            r = out["results"][k].get(pop, {})
            means = [r.get(mm, {}).get("mean", 0) for mm in ("sensitivity", "specificity")]
            sds = [r.get(mm, {}).get("sd", 0) for mm in ("sensitivity", "specificity")]
            pos = x - 0.4 + bw / 2 + i * bw
            ax.bar(pos, means, bw - 0.03, color=col, label=label, zorder=3)
            ax.errorbar(pos, means, yerr=sds, fmt="none", ecolor=TEXT2, elinewidth=1, capsize=3, zorder=4)
            for p_, m_, s_ in zip(pos, means, sds):
                ax.text(p_, m_ + s_ + 0.02, f"{m_:.2f}", ha="center", fontsize=7.5, color=TEXT2)
        ax.set_xticks(x, ["Sensitivity", "Specificity"], color=TEXT)
        ax.set_ylim(0, 1.12)
        ax.set_title(title, loc="left", fontsize=11, color=TEXT)
        ax.grid(axis="y", color=GRID_C, zorder=0)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.tick_params(colors=TEXT2, length=0)
        ax.legend(frameon=False, fontsize=8, loc="upper left", ncol=2)
    fig.suptitle("Nested 5-fold CV, grouped by survey cluster, hill held-out excluded (mean ± SD, survey-weighted)",
                 x=0.01, ha="left", fontsize=11, color=TEXT)
    fig.savefig(RES / "e1_validation.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)

    print("\nmean ± SD across 5 outer folds (survey-weighted)")
    for pop in ("overall", "under_35"):
        print(pop)
        for k in ("TREE", "TREE_U35", "ADA", "USPSTF"):
            r = out["results"][k].get(pop)
            if not r:
                continue
            fmt = lambda mm: f"{r[mm]['mean']:.2f} ± {r[mm]['sd']:.2f}" if mm in r else "n/a"
            print(f"  {k:9s} sens {fmt('sensitivity')}  spec {fmt('specificity')}  yield {fmt('yield')}  auroc {fmt('auroc')}")
    return out


if __name__ == "__main__":
    main()
