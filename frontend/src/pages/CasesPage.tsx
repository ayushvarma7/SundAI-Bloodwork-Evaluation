import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useCases } from "../api/hooks";
import { Badge } from "../components/Badge";
import { Card } from "../components/Card";
import { CaseFilterBar } from "../components/CaseFilterBar";
import { EmptyState } from "../components/EmptyState";
import { ErrorBox } from "../components/ErrorBox";
import { JsonDropzone } from "../components/JsonDropzone";
import { TrendArrow } from "../components/TrendArrow";
import { RowsSkeleton } from "../components/Skeleton";
import { filterCases, isFeatured, type Dataset } from "../lib/caseFilter";
import { fmtDate } from "../lib/format";
import { useViewMode } from "../lib/viewMode";

const MAX_ROWS = 200;

export default function CasesPage() {
  const cases = useCases();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const patient = useViewMode() === "patient";
  const [dataset, setDataset] = useState<Dataset>("all");
  const shown = useMemo(() => filterCases(cases.data ?? [], query, dataset), [cases.data, query, dataset]);
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div className={patient ? "min-w-0 lg:col-span-3" : "min-w-0 lg:col-span-2"}>
        <h1 className="mb-5 font-serif text-4xl">{patient ? "My lab results" : "Cases"}</h1>
        {cases.isLoading && <RowsSkeleton rows={10} />}
        {cases.isError && <ErrorBox error={cases.error} onRetry={() => cases.refetch()} />}
        {cases.data?.length === 0 && <EmptyState title="No cases yet" text="Upload the data team's JSON." />}
        {!!cases.data?.length && (
          <CaseFilterBar cases={cases.data} query={query} onQuery={setQuery} dataset={dataset} onDataset={setDataset} simple={patient} />
        )}
        {!!cases.data?.length && (
          <p className="mb-2 text-xs text-slate-500">
            {shown.length > MAX_ROWS
              ? `Showing the first ${MAX_ROWS} of ${shown.length.toLocaleString()} matching cases. Search to narrow down.`
              : `${shown.length.toLocaleString()} matching case(s)`}
          </p>
        )}
        {!!cases.data?.length && (
          <Card className="overflow-x-auto p-0">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-2 font-medium">{patient ? "Lab result" : "Label"}</th>
                  {!patient && <th className="px-4 py-2 font-medium">Source</th>}
                  <th className="px-4 py-2 text-right font-medium">{patient ? "Tests" : "Labs"}</th>
                  <th className="px-4 py-2 font-medium">{patient ? "Care plan" : "Analyzed"}</th>
                  <th className="px-4 py-2 font-medium">Added</th>
                </tr>
              </thead>
              <tbody>
                {shown.slice(0, MAX_ROWS).map((c) => (
                  <tr
                    key={c.case_id}
                    tabIndex={0}
                    onClick={() => navigate(`/cases/${c.case_id}`)}
                    onKeyDown={(e) => e.key === "Enter" && navigate(`/cases/${c.case_id}`)}
                    className={`cursor-pointer border-t border-slate-100 hover:bg-blue-50 ${isFeatured(c) ? "bg-green-50/60" : ""}`}
                  >
                    <td className="px-4 py-2.5 font-medium text-slate-900">
                      {isFeatured(c) && <span className="mr-1.5 text-amber-500" title="Featured: fit → prediabetic → diabetic journey">★</span>}
                      {c.label}
                      <TrendArrow caseId={c.case_id} label={c.label} />
                    </td>
                    {!patient && <td className="px-4 py-2.5 text-slate-600">{c.source}</td>}
                    <td className="px-4 py-2.5 text-right tabular-nums">{c.n_labs}</td>
                    <td className="px-4 py-2.5">{c.has_analysis ? <Badge color="green">{patient ? "✓ Ready" : "✓ Analyzed"}</Badge> : <span className="text-slate-400">—</span>}</td>
                    <td className="px-4 py-2.5 whitespace-nowrap text-slate-600">{fmtDate(c.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        )}
      </div>
      {!patient && (
        <div className="min-w-0">
          <JsonDropzone />
        </div>
      )}
    </div>
  );
}
