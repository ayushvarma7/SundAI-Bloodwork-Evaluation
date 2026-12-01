/** Simple adult reference bands for colouring lab values. Decision support only. */
export type LabStatus = "normal" | "borderline" | "high";

type Band = { borderline: number; high: number; lowerIsBad?: boolean };
const BANDS: Record<string, Band> = {
  hba1c: { borderline: 5.7, high: 6.5 },
  fasting_glucose: { borderline: 100, high: 126 },
  ldl_c: { borderline: 130, high: 160 },
  total_cholesterol: { borderline: 200, high: 240 },
  triglycerides: { borderline: 150, high: 200 },
  hdl_c: { borderline: 50, high: 40, lowerIsBad: true },
  egfr: { borderline: 90, high: 60, lowerIsBad: true },
  uacr: { borderline: 30, high: 300 },
  creatinine: { borderline: 1.2, high: 1.5 },
};

export function labStatus(name: string, value: number): LabStatus {
  const b = BANDS[name];
  if (!b) return "normal";
  if (b.lowerIsBad) return value < b.high ? "high" : value < b.borderline ? "borderline" : "normal";
  return value >= b.high ? "high" : value >= b.borderline ? "borderline" : "normal";
}

export const STATUS_CHIP: Record<LabStatus, string> = {
  normal: "bg-green-50 text-green-900",
  borderline: "bg-amber-50 text-amber-900 ring-1 ring-amber-200",
  high: "bg-red-50 text-red-800 ring-1 ring-red-200",
};
export const STATUS_LABEL: Record<LabStatus, string> = { normal: "In range", borderline: "Borderline", high: "Out of range" };
