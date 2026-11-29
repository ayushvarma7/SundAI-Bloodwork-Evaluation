import type { ActionType, Priority, Target } from "../api/types";
import type { BadgeColor } from "../components/Badge";

export const PRIORITY_STYLE: Record<Priority, { color: BadgeColor; label: string; dot: string }> = {
  urgent: { color: "red", label: "Urgent", dot: "bg-red-500" },
  high: { color: "amber", label: "High", dot: "bg-amber-500" },
  moderate: { color: "blue", label: "Moderate", dot: "bg-blue-500" },
  routine: { color: "slate", label: "Routine", dot: "bg-slate-400" },
};

export const ACTION_LABEL: Record<ActionType, string> = {
  REPEAT_TEST: "Repeat test",
  ORDER_TEST: "Order test",
  LIFESTYLE: "Lifestyle change",
  MEDICATION_REVIEW: "Medication review",
  REFERRAL: "Referral",
  MONITOR: "Monitor",
  URGENT_CARE: "Urgent care",
  NO_ACTION: "No action",
};

export const TARGET_LABEL: Record<Target, string> = {
  hba1c: "HbA1c",
  fasting_glucose: "Fasting glucose",
  ogtt: "Oral glucose tolerance test",
  lipid_panel: "Lipid panel",
  uacr: "Urine albumin (UACR)",
  egfr_creatinine: "eGFR / creatinine",
  blood_pressure: "Blood pressure",
  weight_bmi: "Weight / BMI",
  diet: "Diet",
  physical_activity: "Physical activity",
  smoking: "Smoking",
  diabetes_prevention_program: "Diabetes prevention program",
  glucose_lowering_medication: "Glucose-lowering medication",
  statin: "Statin",
  bp_medication: "Blood pressure medication",
  endocrinology: "Endocrinology",
  nephrology: "Nephrology",
  primary_care_visit: "Primary care visit",
  eye_exam: "Eye exam",
  foot_exam: "Foot exam",
  other: "Other",
};

export type FindingStatus = "normal" | "borderline" | "abnormal" | "critical" | "unknown";
export const STATUS_STYLE: Record<FindingStatus, { color: BadgeColor; label: string; bold?: boolean; row: string }> = {
  normal: { color: "green", label: "Normal", row: "bg-green-50" },
  borderline: { color: "amber", label: "Borderline", row: "bg-amber-50" },
  abnormal: { color: "red", label: "Abnormal", row: "bg-red-50" },
  critical: { color: "red", label: "Critical", bold: true, row: "bg-red-100" },
  unknown: { color: "slate", label: "Unknown", row: "" },
};

const LAB: Record<string, string> = {
  hba1c: "HbA1c",
  fasting_glucose: "Fasting glucose",
  ldl_c: "LDL-C",
  hdl_c: "HDL-C",
  total_cholesterol: "Total cholesterol",
  triglycerides: "Triglycerides",
  uacr: "UACR",
  egfr: "eGFR",
  creatinine: "Creatinine",
  random_glucose: "Random glucose",
  fasting_insulin: "Fasting insulin",
  hs_crp: "hs-CRP",
  alt: "ALT",
  ast: "AST",
  platelets: "Platelets",
  hemoglobin: "Hemoglobin",
};
export const labLabel = (name: string) => LAB[name] ?? name.replace(/_/g, " ");

/** "REPEAT_TEST:hba1c" → "Repeat test · HbA1c" */
export function actionKeyLabel(key: string) {
  const [a, t] = key.split(":");
  return `${ACTION_LABEL[a as ActionType] ?? a} · ${TARGET_LABEL[t as Target] ?? t ?? ""}`;
}

export const DISCLAIMER = "Decision support only, not medical advice or a diagnosis.";
