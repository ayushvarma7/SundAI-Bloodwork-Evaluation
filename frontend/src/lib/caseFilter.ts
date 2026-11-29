import type { CaseSummary } from "../api/types";

export type Dataset = "all" | "nhanes" | "synthetic" | "other";
export const DATASETS: { id: Dataset; label: string }[] = [
  { id: "all", label: "All" },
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
      (dataset === "all" || datasetOf(c) === dataset) &&
      (!q || c.label.toLowerCase().includes(q) || c.case_id.toLowerCase().includes(q)),
  );
}

export function countByDataset(cases: CaseSummary[]): Record<Dataset, number> {
  const out: Record<Dataset, number> = { all: cases.length, nhanes: 0, synthetic: 0, other: 0 };
  for (const c of cases) out[datasetOf(c)] += 1;
  return out;
}
