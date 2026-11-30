import type { CaseSummary } from "../api/types";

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

export function datasetOf(c: CaseSummary): Exclude<Dataset, "all"> {
  if (c.case_id.startsWith("syn-")) return "synthetic";
  if (c.source.startsWith("nhanes")) return "nhanes";
  return "other";
}

export function filterCases(cases: CaseSummary[], query: string, dataset: Dataset): CaseSummary[] {
  const q = query.trim().toLowerCase();
  return cases.filter(
    (c) =>
      (dataset === "all" || (dataset === "featured" ? isFeatured(c) : datasetOf(c) === dataset)) &&
      (!q || c.label.toLowerCase().includes(q) || c.case_id.toLowerCase().includes(q)),
  ).sort((a, b) => Number(isFeatured(b)) - Number(isFeatured(a)));
}

export function countByDataset(cases: CaseSummary[]): Record<Dataset, number> {
  const out: Record<Dataset, number> = { all: cases.length, featured: 0, nhanes: 0, synthetic: 0, other: 0 };
  for (const c of cases) {
    out[datasetOf(c)] += 1;
    if (isFeatured(c)) out.featured += 1;
  }
  return out;
}
