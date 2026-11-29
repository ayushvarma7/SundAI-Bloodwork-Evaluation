"""E3: variation in A1c goals. Weighted distribution of DIQ291 ("What does Dr say A1C should be?") among adults
with diagnosed diabetes (DIQ010 == 1), WTMECPRP, Taylor-linearized 95% CIs.

Codes verified against the CDC P_DIQ codebook (2026-11-29):
1 <6, 2 <7, 3 <8, 4 <9, 5 <10, 6 Provider did not specify goal, 77 Refused, 99 Don't know.
Different goals at different ages can be guideline-concordant (ADA §6/§13); "no goal" and "don't know" are the gap.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from survey import domain_proportion  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data" / "nhanes_diabetes_2017_2020.csv"
RES = REPO / "ml" / "results"
LABELS = {1: "Less than 6%", 2: "Less than 7%", 3: "Less than 8%", 4: "Less than 9%", 5: "Less than 10%",
          6: "Provider did not specify goal", 99: "Don't know", 77: "Refused"}
HIGHLIGHT, NEUTRAL, TEXT, TEXT2, GRID = "#257de0", "#b4b4b4", "#191919", "#666666", "#e6e6e6"


def main() -> dict:
    df = pd.read_csv(DATA)
    dx = df["DIQ010"] == 1
    asked = dx & df["DIQ291"].notna()
    out = {"domain": "diagnosed diabetes (DIQ010 == 1) answering DIQ291", "weight": "WTMECPRP",
           "n_diagnosed": int(dx.sum()), "n_answered": int(asked.sum()), "categories": {}, "by_age": {}}
    for code, label in LABELS.items():
        out["categories"][label] = {"code": code, **domain_proportion(df, df["DIQ291"] == code, asked, "WTMECPRP")}
    no_goal = df["DIQ291"].isin([6, 99])
    out["no_goal_or_dont_know"] = domain_proportion(df, no_goal, asked, "WTMECPRP")
    for name, m in {"age_under_65": df["age"] < 65, "age_65_plus": df["age"] >= 65}.items():
        out["by_age"][name] = {
            "no_goal_or_dont_know": domain_proportion(df, no_goal, asked & m, "WTMECPRP"),
            "goal_below_7": domain_proportion(df, df["DIQ291"].isin([1, 2]), asked & m, "WTMECPRP"),
        }
    RES.mkdir(parents=True, exist_ok=True)
    (RES / "e3_a1c_goals.json").write_text(json.dumps(out, indent=2))

    # chart: horizontal bars, one highlighted category
    order = [l for l in LABELS.values() if l != "Refused"]
    est = [out["categories"][l]["estimate"] for l in order]
    lo = [out["categories"][l]["estimate"] - out["categories"][l]["ci95"][0] for l in order]
    hi = [out["categories"][l]["ci95"][1] - out["categories"][l]["estimate"] for l in order]
    colors = [HIGHLIGHT if l in ("Provider did not specify goal", "Don't know") else NEUTRAL for l in order]
    fig, ax = plt.subplots(figsize=(8, 4.2), dpi=150)
    y = range(len(order))[::-1]
    ax.barh(list(y), est, height=0.62, color=colors, zorder=3)
    ax.errorbar(est, list(y), xerr=[lo, hi], fmt="none", ecolor=TEXT2, elinewidth=1, capsize=3, zorder=4)
    for yi, e, h in zip(y, est, hi):
        ax.text(e + h + 0.01, yi, "<1%" if e < 0.005 else f"{e:.0%}", va="center", fontsize=8.5, color=TEXT)
    ax.set_yticks(list(y), order, color=TEXT, fontsize=9)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set_xlim(0, max(e + h for e, h in zip(est, hi)) + 0.08)
    ax.grid(axis="x", color=GRID, zorder=0)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(TEXT2)
    ax.tick_params(colors=TEXT2, length=0)
    ng = out["no_goal_or_dont_know"]
    ax.set_title(f"What A1c goal did your doctor give? {ng['estimate']:.0%} had no goal or didn't know",
                 loc="left", color=TEXT, fontsize=11)
    fig.text(0.01, -0.03, f"US adults with diagnosed diabetes, NHANES 2017–Mar 2020 (n={out['n_answered']}), "
             "survey-weighted, 95% CI. Source: DIQ291.", color=TEXT2, fontsize=7.5)
    fig.savefig(RES / "e3_a1c_goals.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)

    print(f"no goal or don't know: {ng['estimate']:.1%} ({ng['ci95'][0]:.1%}-{ng['ci95'][1]:.1%}), n={out['n_answered']}")
    for l in order:
        c = out["categories"][l]
        print(f"  {l:32s} {c['estimate']:.1%}  ({c['ci95'][0]:.1%}-{c['ci95'][1]:.1%})  n={c['n_events_unweighted']}")
    for k, v in out["by_age"].items():
        print(f"  {k}: no goal/DK {v['no_goal_or_dont_know']['estimate']:.1%}, goal <7 {v['goal_below_7']['estimate']:.1%}")
    return out


if __name__ == "__main__":
    main()
