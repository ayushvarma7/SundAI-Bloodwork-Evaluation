import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useCases, useDoctors, useEvaluations, useStartEvaluation } from "../api/hooks";
import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import { ErrorBox } from "../components/ErrorBox";
import { RunStatusBadge } from "../components/RunStatusBadge";
import { Spinner } from "../components/Spinner";
import { fmtDate } from "../lib/format";

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="h-4 w-4" />
      {label}
    </label>
  );
}

export default function EvaluatePage() {
  const doctors = useDoctors();
  const cases = useCases();
  const runs = useEvaluations();
  const start = useStartEvaluation();
  const navigate = useNavigate();

  const [caseIds, setCaseIds] = useState<string[]>([]);
  const [docIds, setDocIds] = useState<string[]>([]);
  const [judge, setJudge] = useState(true);
  const [consensus, setConsensus] = useState(true);

  useEffect(() => {
    if (doctors.data && docIds.length === 0) setDocIds(doctors.data.map((d) => d.doctor_id));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doctors.data]);

  const toggle = (list: string[], set: (v: string[]) => void, id: string) =>
    set(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  const allCases = !!cases.data?.length && caseIds.length === cases.data.length;
  const n = caseIds.length;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Doctor Panel</h1>

      <Card title="The five doctors">
        <p className="mb-4 text-sm text-slate-600">
          Each doctor reads the same evidence and the same patient, but follows a different clinical style. A blinded judge
          scores every plan and an adjudicator writes a consensus plan.
        </p>
        {doctors.isLoading && <Spinner />}
        {doctors.isError && <ErrorBox error={doctors.error} />}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {doctors.data?.map((d) => (
            <div key={d.doctor_id} className="rounded-lg border border-slate-200 border-t-4 p-3" style={{ borderTopColor: d.color }}>
              <p className="font-semibold">{d.name}</p>
              <p className="text-xs uppercase tracking-wide text-slate-500">{d.style}</p>
              <p className="mt-2 text-sm text-slate-600">{d.description}</p>
            </div>
          ))}
        </div>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="New run">
          <div className="space-y-4">
            <div>
              <div className="mb-1 flex items-center justify-between">
                <p className="text-sm font-medium">Cases</p>
                <Toggle label="Select all" checked={allCases} onChange={(v) => setCaseIds(v ? cases.data!.map((c) => c.case_id) : [])} />
              </div>
              {cases.isLoading && <Spinner />}
              {cases.data?.length === 0 && <p className="text-sm text-slate-500">No cases yet. Upload some on the Cases page.</p>}
              <div className="max-h-48 space-y-1 overflow-y-auto rounded-md border border-slate-200 p-2">
                {cases.data?.map((c) => (
                  <Toggle key={c.case_id} label={c.label} checked={caseIds.includes(c.case_id)} onChange={() => toggle(caseIds, setCaseIds, c.case_id)} />
                ))}
              </div>
            </div>
            <div>
              <p className="mb-1 text-sm font-medium">Doctors</p>
              <div className="grid gap-1 sm:grid-cols-2">
                {doctors.data?.map((d) => (
                  <Toggle key={d.doctor_id} label={d.name} checked={docIds.includes(d.doctor_id)} onChange={() => toggle(docIds, setDocIds, d.doctor_id)} />
                ))}
              </div>
            </div>
            <div className="flex flex-wrap gap-4">
              <Toggle label="Blinded judge" checked={judge} onChange={setJudge} />
              <Toggle label="Consensus plan" checked={consensus} onChange={setConsensus} />
            </div>
            <p className="text-xs text-slate-500">
              ≈ ${(0.5 * n).toFixed(2)} and {2 * n} min with the real model
            </p>
            {start.isError && <ErrorBox error={start.error} />}
            <button
              disabled={n === 0 || docIds.length === 0 || start.isPending}
              onClick={() =>
                start.mutate({
                  case_ids: caseIds,
                  doctor_ids: docIds.length === (doctors.data?.length ?? 5) ? null : docIds,
                  include_judge: judge,
                  include_consensus: consensus,
                })
              }
              className="rounded-md bg-blue-600 px-4 py-2 font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {start.isPending ? "Starting…" : "Run doctor panel"}
            </button>
          </div>
        </Card>

        <Card title="Previous runs" className="overflow-x-auto">
          {runs.isLoading && <Spinner />}
          {runs.isError && <ErrorBox error={runs.error} onRetry={() => runs.refetch()} />}
          {runs.data?.length === 0 && <EmptyState title="No runs yet" />}
          {!!runs.data?.length && (
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase text-slate-500">
                <tr>
                  <th className="py-2 pr-3 font-medium">Run</th>
                  <th className="py-2 pr-3 font-medium">Status</th>
                  <th className="py-2 pr-3 text-right font-medium">Cases</th>
                  <th className="py-2 pr-3 text-right font-medium">Progress</th>
                  <th className="py-2 font-medium">Created</th>
                </tr>
              </thead>
              <tbody>
                {runs.data.map((r) => (
                  <tr
                    key={r.run_id}
                    tabIndex={0}
                    onClick={() => navigate(`/evaluate/${r.run_id}`)}
                    onKeyDown={(e) => e.key === "Enter" && navigate(`/evaluate/${r.run_id}`)}
                    className="cursor-pointer border-t border-slate-100 hover:bg-blue-50"
                  >
                    <td className="py-2 pr-3 font-mono text-xs">{r.run_id}</td>
                    <td className="py-2 pr-3"><RunStatusBadge status={r.status} /></td>
                    <td className="py-2 pr-3 text-right tabular-nums">{r.n_cases}</td>
                    <td className="py-2 pr-3 text-right tabular-nums">{r.progress.done}/{r.progress.total}</td>
                    <td className="py-2 whitespace-nowrap">{fmtDate(r.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
    </div>
  );
}
