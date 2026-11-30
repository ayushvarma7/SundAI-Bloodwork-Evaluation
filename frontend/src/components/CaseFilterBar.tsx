import clsx from "clsx";
import type { CaseSummary } from "../api/types";
import { countByDataset, DATASETS, type Dataset } from "../lib/caseFilter";

export function CaseFilterBar({
  cases, query, onQuery, dataset, onDataset, simple = false,
}: {
  cases: CaseSummary[];
  query: string;
  onQuery: (v: string) => void;
  dataset: Dataset;
  onDataset: (v: Dataset) => void;
  simple?: boolean;
}) {
  const counts = countByDataset(cases);
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2">
      <input
        type="search"
        value={query}
        onChange={(e) => onQuery(e.target.value)}
        placeholder={simple ? "Search your results (e.g. A1c 7)" : "Search label or id (e.g. syn-normal_pre_dm-01, A1c 7)"}
        aria-label="Search cases"
        className="w-full basis-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
      />
      {DATASETS.filter((d) => !simple || d.id === "all" || d.id === "featured").map((d) => (
        <button
          key={d.id}
          type="button"
          onClick={() => onDataset(d.id)}
          className={clsx(
            "rounded-full border px-3 py-1 text-xs",
            dataset === d.id ? "border-blue-600 bg-blue-600 text-white" : "border-slate-300 text-slate-700 hover:bg-slate-50",
          )}
        >
          {d.label} ({counts[d.id].toLocaleString()})
        </button>
      ))}
    </div>
  );
}
