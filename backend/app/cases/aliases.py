"""Alias tables from contracts/README.md. Keys are normalized with norm()."""
import re


def norm(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def _labs(canonical: str, unit: str | None, *aliases: str) -> dict[str, tuple[str, str | None]]:
    return {norm(a): (canonical, unit) for a in (canonical, *aliases)}


# normalized alias -> (canonical lab name, default unit)
LAB_ALIASES: dict[str, tuple[str, str | None]] = {
    **_labs("hba1c", "%", "a1c", "hemoglobin_a1c", "glycohemoglobin", "glycated_hemoglobin",
            "hba1c_pct", "lbxgh"),
    **_labs("fasting_glucose", "mg/dL", "fpg", "glucose_fasting", "glucose_fasting_mg_dl",
            "fasting_plasma_glucose", "lbxglu"),
    **_labs("random_glucose", "mg/dL", "glucose", "glucose_serum_mg_dl", "lbxsgl"),
    **_labs("ldl_c", "mg/dL", "ldl", "ldl_cholesterol", "ldl_friedewald_mg_dl", "ldl_nih_mg_dl", "lbdldl"),
    **_labs("hdl_c", "mg/dL", "hdl", "hdl_cholesterol", "hdl_mg_dl", "lbdhdd"),
    **_labs("triglycerides", "mg/dL", "tg", "triglycerides_mg_dl", "lbxtr"),
    **_labs("total_cholesterol", "mg/dL", "tc", "total_chol_mg_dl", "cholesterol", "lbxtc"),
    **_labs("uacr", "mg/g", "acr", "albumin_creatinine_ratio", "urine_alb_creat_mg_g", "urdact"),
    **_labs("creatinine", "mg/dL", "serum_creatinine", "creatinine_mg_dl", "lbxscr"),
    **_labs("egfr", "mL/min/1.73m2"),
    **_labs("fasting_insulin", "uU/mL", "insulin", "insulin_uu_ml", "lbxin"),
    **_labs("hs_crp", "mg/L", "crp", "hscrp", "hscrp_mg_l", "lbxhscrp"),
    **_labs("alt", "U/L", "alt_u_l", "lbxsatsi"),
    **_labs("ast", "U/L", "ast_u_l", "lbxsassi"),
    **_labs("hemoglobin", "g/dL", "hgb", "hemoglobin_g_dl", "lbxhgb"),
    **_labs("platelets", "10^3/uL", "plt", "platelets_k_ul", "lbxpltsi"),
}


def _fields(field: str, *aliases: str) -> dict[str, str]:
    return {norm(a): field for a in (field, *aliases)}


# normalized alias -> Patient field
PATIENT_ALIASES: dict[str, str] = {
    **_fields("age", "age_years", "ridageyr"),
    **_fields("sex", "gender", "riagendr"),
    **_fields("race_ethnicity", "race", "ethnicity", "race_eth", "ridreth3"),
    **_fields("bmi", "bmxbmi"),
    **_fields("waist_cm", "waist", "bmxwaist"),
    **_fields("sbp", "systolic", "bpxosy1", "bpxosy2", "bpxosy3"),
    **_fields("dbp", "diastolic", "bpxodi1", "bpxodi2", "bpxodi3"),
    **_fields("smoker", "smoking", "smoking_status"),
    **_fields("has_diabetes", "diabetes", "told_diabetes", "diq010"),
    **_fields("pregnant", "ridexprg"),
    **_fields("medications", "meds", "rx_drugs"),
}

# normalized alias -> PatientCase field
CASE_ALIASES: dict[str, str] = {
    "caseid": "case_id", "id": "case_id", "patientid": "case_id", "seqn": "case_id",
    "date": "panel_date", "paneldate": "panel_date", "collectedat": "panel_date",
    "notes": "notes", "expectedactions": "expected_actions",
    "label": "label", "name": "label", "source": "source",
}

LAB_CONTAINERS = {"labs", "results", "biomarkers", "tests", "panel", "labresults"}
RECORD_LISTS = ("cases", "patients", "records", "data", "items")

LAB_SHORT = {"hba1c": "A1c", "fasting_glucose": "FPG", "ldl_c": "LDL", "hdl_c": "HDL",
             "triglycerides": "TG", "uacr": "UACR", "egfr": "eGFR", "creatinine": "Cr"}
