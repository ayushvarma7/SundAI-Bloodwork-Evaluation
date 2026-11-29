"""Design-based estimates for NHANES: weighted domain proportions with Taylor-linearized SEs.

Variance uses the with-replacement PSU approximation (the NHANES-recommended default):
  V = sum_h n_h/(n_h-1) * sum_j (z_hj - zbar_h)^2,  z_hj = PSU totals of the linearized variable.
Domain estimates keep every record (zeros outside the domain), so subpopulation SEs are correct.
CIs use a t distribution with df = #PSUs - #strata.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats


def domain_proportion(df: pd.DataFrame, y: pd.Series, domain: pd.Series, weight: str,
                      psu: str = "SDMVPSU", strata: str = "SDMVSTRA") -> dict:
    """Weighted share of `y` (bool) within `domain` (bool). Rows with NaN weight are dropped."""
    ok = df[weight].notna() & (df[weight] > 0)
    d = df.loc[ok]
    w = d[weight].to_numpy(float)
    dom = domain.loc[ok].fillna(False).to_numpy(bool)
    yy = y.loc[ok].fillna(False).to_numpy(bool) & dom

    denom = (w * dom).sum()
    if denom == 0:
        return {"n": 0}
    p = (w * yy).sum() / denom
    z = w * dom * (yy - p) / denom  # linearized ratio estimator

    tmp = pd.DataFrame({"h": d[strata].to_numpy(), "j": d[psu].to_numpy(), "z": z})
    psu_tot = tmp.groupby(["h", "j"])["z"].sum().reset_index()
    var = 0.0
    for _, g in psu_tot.groupby("h"):
        n_h = len(g)
        if n_h > 1:
            var += n_h / (n_h - 1) * ((g["z"] - g["z"].mean()) ** 2).sum()
    se = float(np.sqrt(var))
    dfree = psu_tot.shape[0] - psu_tot["h"].nunique()
    t = stats.t.ppf(0.975, dfree)
    return {
        "estimate": round(float(p), 4),
        "se": round(se, 4),
        "ci95": [round(max(0.0, p - t * se), 4), round(min(1.0, p + t * se), 4)],
        "n_unweighted": int(dom.sum()),
        "n_events_unweighted": int(yy.sum()),
        "weighted_population": round(float(denom)),
        "df": int(dfree),
    }
