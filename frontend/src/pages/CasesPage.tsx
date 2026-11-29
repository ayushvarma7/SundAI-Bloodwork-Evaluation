import { useNavigate } from "react-router-dom";
import { useCases } from "../api/hooks";
import { Badge } from "../components/Badge";
import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import { ErrorBox } from "../components/ErrorBox";
import { JsonDropzone } from "../components/JsonDropzone";
import { Spinner } from "../components/Spinner";
import { fmtDate } from "../lib/format";

export default function CasesPage() {
  const cases = useCases();
  const navigate = useNavigate();
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div className="min-w-0 lg:col-span-2">
        <h1 className="mb-5 font-serif text-4xl">Cases</h1>
        {cases.isLoading && <Spinner label="Loading cases…" />}
        {cases.isError && <ErrorBox error={cases.error} onRetry={() => cases.refetch()} />}
        {cases.data?.length === 0 && <EmptyState title="No cases yet" text="Upload the data team's JSON." />}
        {!!cases.data?.length && (
          <Card className="overflow-x-auto p-0">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-2 font-medium">Label</th>
                  <th className="px-4 py-2 font-medium">Source</th>
                  <th className="px-4 py-2 text-right font-medium">Labs</th>
                  <th className="px-4 py-2 font-medium">Analyzed</th>
                  <th className="px-4 py-2 font-medium">Added</th>
                </tr>
              </thead>
              <tbody>
                {cases.data.map((c) => (
                  <tr
                    key={c.case_id}
                    tabIndex={0}
                    onClick={() => navigate(`/cases/${c.case_id}`)}
                    onKeyDown={(e) => e.key === "Enter" && navigate(`/cases/${c.case_id}`)}
                    className="cursor-pointer border-t border-slate-100 hover:bg-blue-50"
                  >
                    <td className="px-4 py-2.5 font-medium text-slate-900">{c.label}</td>
                    <td className="px-4 py-2.5 text-slate-600">{c.source}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{c.n_labs}</td>
                    <td className="px-4 py-2.5">{c.has_analysis ? <Badge color="green">✓ Analyzed</Badge> : <span className="text-slate-400">—</span>}</td>
                    <td className="px-4 py-2.5 whitespace-nowrap text-slate-600">{fmtDate(c.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        )}
      </div>
      <div className="min-w-0">
        <JsonDropzone />
      </div>
    </div>
  );
}
