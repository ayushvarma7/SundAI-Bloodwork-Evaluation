"""Panel normalization: unit checks/conversion, BP means, eGFR, composite flags, pathway."""
from __future__ import annotations

from statistics import mean
from typing import Any

# panel lab key -> (rule variable, canonical unit, {alt unit: factor-or-callable}, plausible canonical range)
LABS: dict[str, tuple[str, str, dict[str, Any], tuple[float, float]]] = {
    "hba1c": ("hba1c", "%", {"mmol/mol": lambda x: 0.09148 * x + 2.152}, (3.0, 20.0)),
    "fasting_glucose": ("fpg", "mg/dL", {"mmol/L": 18.016}, (20.0, 1500.0)),
    "ldl_c": ("ldl", "mg/dL", {"mmol/L": 38.67}, (5.0, 600.0)),
    "hdl_c": ("hdl", "mg/dL", {"mmol/L": 38.67}, (5.0, 200.0)),
    "total_cholesterol": ("tc", "mg/dL", {"mmol/L": 38.67}, (50.0, 1000.0)),
    "triglycerides": ("tg", "mg/dL", {"mmol/L": 88.57}, (10.0, 10000.0)),
    "uacr": ("uacr", "mg/g", {"mg/mmol": 8.84}, (0.0, 30000.0)),
    "creatinine": ("creatinine", "mg/dL", {"umol/L": 1 / 88.4, "µmol/L": 1 / 88.4}, (0.1, 25.0)),
    "fasting_insulin": ("insulin", "uU/mL", {"µU/mL": 1.0, "mU/L": 1.0, "pmol/L": 1 / 6.0}, (0.5, 1000.0)),
    "random_glucose": ("rpg", "mg/dL", {"mmol/L": 18.016}, (20.0, 2000.0)),
    "ast": ("ast", "U/L", {"IU/L": 1.0}, (3.0, 5000.0)),
    "alt": ("alt", "U/L", {"IU/L": 1.0}, (3.0, 5000.0)),
    "platelets": ("platelets", "10^3/uL", {"10^9/L": 1.0, "K/uL": 1.0}, (5.0, 2000.0)),
    "hemoglobin": ("hemoglobin", "g/dL", {"g/L": 0.1}, (3.0, 25.0)),
}

_UNIT_ALIASES = {"mg/dl": "mg/dL", "mmol/l": "mmol/L", "percent": "%", "mg/g creatinine": "mg/g",
                 "umol/l": "umol/L", "uu/ml": "uU/mL"}


class PanelError(ValueError):
    pass


def ckd_epi_2021(scr_mg_dl: float | None, age: float | None, sex: str | None) -> float | None:
    """CKD-EPI 2021 race-free creatinine equation (Inker et al., NEJM 2021). mL/min/1.73m2."""
    if scr_mg_dl is None or age is None or sex not in ("M", "F") or scr_mg_dl <= 0:
        return None
    female = sex == "F"
    kappa = 0.7 if female else 0.9
    alpha = -0.241 if female else -0.302
    ratio = scr_mg_dl / kappa
    egfr = 142 * min(ratio, 1.0) ** alpha * max(ratio, 1.0) ** -1.200 * 0.9938 ** age
    if female:
        egfr *= 1.012
    return round(egfr, 1)


def _convert(key: str, raw: Any, warnings: list[str]) -> float | None:
    if raw is None:
        return None
    var, canon, alts, (lo, hi) = LABS[key]
    if isinstance(raw, dict):
        value, unit = raw.get("value"), raw.get("unit")
    else:
        value, unit = raw, None
    if value is None:
        return None
    value = float(value)
    if unit:
        unit = _UNIT_ALIASES.get(unit.strip().lower(), unit.strip())
    if unit and unit != canon:
        if unit not in alts:
            raise PanelError(f"{key}: unsupported unit {unit!r} (expected {canon} or {sorted(alts)})")
        f = alts[unit]
        value = f(value) if callable(f) else value * f
    value = round(value, 2)
    if not lo <= value <= hi:
        warnings.append(f"{key}={value} {canon} is outside the plausible range {lo}-{hi}; check the unit")
    return value


def normalize(panel: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Return (env for rule evaluation, warnings)."""
    warnings: list[str] = []
    labs = panel.get("labs") or {}
    unknown = set(labs) - LABS.keys()
    if unknown:
        raise PanelError(f"unknown lab(s): {sorted(unknown)}")

    env: dict[str, Any] = {LABS[k][0]: _convert(k, labs.get(k), warnings) for k in LABS}

    sex = panel.get("sex")
    age = panel.get("age")
    sbp_list = [x for x in (panel.get("sbp") or []) if x is not None]
    dbp_list = [x for x in (panel.get("dbp") or []) if x is not None]
    env["sbp"] = round(mean(sbp_list), 1) if sbp_list else None
    env["dbp"] = round(mean(dbp_list), 1) if dbp_list else None
    env["egfr"] = ckd_epi_2021(env["creatinine"], age, sex)

    env.update(
        age=age,
        sex=sex,
        bmi=panel.get("bmi"),
        waist=panel.get("waist_cm"),
        asian=panel.get("race_eth") == "nh_asian",
        has_diabetes=bool(panel.get("has_diabetes")),
        on_statin=bool(panel.get("on_statin", False)),
        on_insulin=bool(panel.get("on_insulin", False)),
        on_sulfonylurea=bool(panel.get("on_sulfonylurea", False)),
        family_hx=bool(panel.get("family_hx_diabetes", False)),
        cvd_history=bool(panel.get("cvd_history", False)),
        smoker=bool(panel.get("smoker", False)),
        htn_history=bool(panel.get("htn_history", False)),
    )

    def ge(v, t):
        return v is not None and v >= t

    def lt(v, t):
        return v is not None and v < t

    a1c, fpg = env["hba1c"], env["fpg"]
    bp_high = ge(env["sbp"], 130) or ge(env["dbp"], 80)
    dm_range = ge(a1c, 6.5) or ge(fpg, 126)
    pre_range = (a1c is not None and 5.7 <= a1c < 6.5) or (fpg is not None and 100 <= fpg < 126)
    env["prediabetes"] = pre_range and not dm_range
    env["glycemia_normal"] = (a1c is not None or fpg is not None) and not pre_range and not dm_range
    env["bp_high"] = bp_high
    env["risk_factor"] = (
        env["family_hx"] or env["cvd_history"] or env["htn_history"] or bp_high
        or lt(env["hdl"], 35) or (env["tg"] is not None and env["tg"] > 250)
    )
    env["cv_risk_factor"] = (
        env["cvd_history"] or env["htn_history"] or bp_high or env["smoker"]
        or ge(env["uacr"], 30) or lt(env["egfr"], 60) or ge(env["ldl"], 100)
    )
    waist_cut = 102 if sex == "M" else 88
    hdl_cut = 40 if sex == "M" else 50
    env["waist_high"] = ge(env["waist"], waist_cut)
    env["hdl_low"] = lt(env["hdl"], hdl_cut)
    # FIB-4 = age x AST / (platelets x sqrt(ALT))  (Sterling 2006)
    ast, alt, plt = env["ast"], env["alt"], env["platelets"]
    env["fib4"] = round(age * ast / (plt * alt ** 0.5), 2) if None not in (age, ast, alt, plt) and alt > 0 and plt > 0 else None
    hb = env["hemoglobin"]
    env["anemia"] = hb is not None and hb < (13.0 if sex == "M" else 12.0)  # WHO cut-offs
    env["hypo_risk_meds"] = env["on_insulin"] or env["on_sulfonylurea"]
    env["pathway"] = "B" if env["has_diabetes"] else "A"
    return env, warnings
