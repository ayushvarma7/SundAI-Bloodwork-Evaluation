import clsx from "clsx";
import type { CaseSummary } from "../api/types";
import { countByDataset, DATASETS, type Dataset } from "../lib/caseFilter";

export function CaseFilterBar({
  cases, query, onQuery, dataset, onDataset,
}: {
  cases: CaseSummary[];
  query: string;
  onQuery: (v: string) => void;
  dataset: Dataset;
  onDataset: (v: Dataset) => void;
}) {
  const counts = countByDataset(cases);
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2">
      <input
        type="search"
        value={query}
        onChange={(e) => onQuery(e.target.value)}
        placeholder="Search label or id (e.g. syn-normal_pre_dm-01, A1c 7)"
        aria-label="Search cases"
        className="min-w-0 flex-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm"
      />
      {DATASETS.map((d) => (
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
