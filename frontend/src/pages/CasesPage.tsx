import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useCasePage } from "../api/hooks";
import { Badge } from "../components/Badge";
import { Card } from "../components/Card";
import { CaseFilterBar } from "../components/CaseFilterBar";
import { EmptyState } from "../components/EmptyState";
import { ErrorBox } from "../components/ErrorBox";
import { JsonDropzone } from "../components/JsonDropzone";
import { Pager, useServerPager } from "../components/Pager";
import { TrendArrow } from "../components/TrendArrow";
import { RowsSkeleton } from "../components/Skeleton";
import { isFeatured, type Dataset } from "../lib/caseFilter";
import { useDebounced } from "../lib/useDebounced";
import { fmtDate } from "../lib/format";
import { useViewMode } from "../lib/viewMode";


export default function CasesPage() {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const patient = useViewMode() === "patient";
  const [dataset, setDataset] = useState<Dataset>("all");
  const q = useDebounced(query);
  const pager = useServerPager();
  // Only the visible page is fetched; search, filter and counts run on the server.
  const cases = useCasePage({ offset: pager.offset, limit: pager.size, q, dataset });
  const rows = cases.data?.items ?? [];
  const empty = cases.data && cases.data.counts.all === 0 && !q;
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div className={patient ? "min-w-0 lg:col-span-3" : "min-w-0 lg:col-span-2"}>
        <h1 className="mb-5 font-serif text-4xl">{patient ? "My lab results" : "Cases"}</h1>
        {cases.isLoading && <RowsSkeleton rows={10} />}
        {cases.isError && <ErrorBox error={cases.error} onRetry={() => cases.refetch()} />}
        {empty && <EmptyState title="No cases yet" text="Upload the data team's JSON." />}
        {cases.data && !empty && (
          <CaseFilterBar
            counts={cases.data.counts}
            query={query}
            onQuery={(v) => { setQuery(v); pager.setPage(0); }}
            dataset={dataset}
            onDataset={(v) => { setDataset(v); pager.setPage(0); }}
            simple={patient}
          />
        )}
        {cases.data && !empty && (
          <Card className={`overflow-x-auto p-0 transition-opacity ${cases.isPlaceholderData ? "opacity-60" : ""}`}>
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
                {rows.map((c) => (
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
        {cases.data && !empty && <Pager pager={pager.state(cases.data.total)} label={patient ? "results" : "cases"} />}
      </div>
      {!patient && (
        <div className="min-w-0">
          <JsonDropzone />
        </div>
      )}
    </div>
  );
}
