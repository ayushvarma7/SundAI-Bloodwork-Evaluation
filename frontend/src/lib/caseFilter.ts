export type Dataset = "all" | "featured" | "nhanes" | "synthetic" | "other";

/** Starred dataset: a person who goes from fit (normal) to prediabetes to diabetes. */
export const FEATURED_PREFIX = "syn-normal_pre_dm-";
export const isFeatured = (c: { case_id: string }) => c.case_id.startsWith(FEATURED_PREFIX);
export const DATASETS: { id: Dataset; label: string }[] = [
  { id: "all", label: "All" },
  { id: "featured", label: "★ Fit → prediabetic" },
  { id: "nhanes", label: "NHANES (real)" },
  { id: "synthetic", label: "Synthetic" },
  { id: "other", label: "Other" },
];
