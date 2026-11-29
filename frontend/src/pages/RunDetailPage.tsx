import clsx from "clsx";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useDoctors, useEvaluation } from "../api/hooks";
import type { CaseResult, Doctor } from "../api/types";
import { AgreementHeatmap, kappaLabel } from "../components/AgreementHeatmap";
import { Card } from "../components/Card";
import { CompositeChart } from "../components/CompositeChart";
import { ContestedList } from "../components/ContestedList";
import { DisagreementTable } from "../components/DisagreementTable";
import { ErrorBox } from "../components/ErrorBox";
import { EvidenceProvider } from "../components/EvidenceDrawer";
import { EvidenceList } from "../components/EvidenceList";
import { JudgeTable } from "../components/JudgeTable";
import { Leaderboard } from "../components/Leaderboard";
import { PlanColumn } from "../components/PlanColumn";
import { ProgressBar } from "../components/ProgressBar";
import { RunStatusBadge } from "../components/RunStatusBadge";
import { Spinner } from "../components/Spinner";
import { num, pct, usd } from "../lib/format";

const DOT: Record<CaseResult["status"], string> = {
  pending: "bg-slate-400",
  running: "bg-blue-500 animate-pulse",
  done: "bg-green-500",
  error: "bg-red-500",
};

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-slate-50 px-4 py-2">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="text-lg font-bold tabular-nums">{value}</p>
    </div>
  );
}

function CaseComparison({ c, doctors }: { c: CaseResult; doctors: Doctor[] }) {
  if (c.status === "pending" || c.status === "running") return <Spinner label="Doctors are writing plans…" />;
  if (c.status === "error") return <ErrorBox error={c.error ?? "Case failed"} />;
  const m = c.metrics;
  const docOrder = doctors.filter((d) => c.doctor_plans.some((p) => p.doctor_id === d.doctor_id));
  return (
    <EvidenceProvider evidence={c.reference?.evidence}>
      <div className="space-y-4">
        {m && (
          <div className="flex flex-wrap gap-3">
            <Metric label="Fleiss κ" value={num(m.fleiss_kappa, 2)} />
            <Metric label="Top-priority agreement" value={pct(m.top_priority_agreement)} />
            <Metric label="Timeframe spread" value={m.timeframe_spread_days == null ? "—" : `${m.timeframe_spread_days} days`} />
          </div>
        )}
        <div className="overflow-x-auto pb-2">
          <div className="grid min-w-[1100px] grid-cols-7 gap-2 xl:min-w-0">
            <PlanColumn title="Reference" headerColor="#a29d94" plan={c.reference?.plan ?? null} />
            {docOrder.map((d) => {
              const dp = c.doctor_plans.find((p) => p.doctor_id === d.doctor_id)!;
              return (
                <PlanColumn
                  key={d.doctor_id}
                  title={d.name}
                  headerColor={d.color}
                  plan={dp.plan}
                  error={dp.error}
                  judge={c.judge?.find((j) => j.doctor_id === d.doctor_id)}
                />
              );
            })}
            {c.consensus && <PlanColumn title="Consensus" headerColor="#181917" plan={c.consensus} />}
          </div>
        </div>
        <Card title="Where the doctors disagree">
          <DisagreementTable rows={c.disagreements} doctors={docOrder} />
        </Card>
        {c.judge && c.judge.length > 0 && (
          <Card title="Blinded judge scores (1–5)">
            <JudgeTable scores={c.judge} doctors={doctors} />
          </Card>
        )}
        {c.reference && (
          <Card title={`Reference evidence (${c.reference.evidence.length})`}>
            <EvidenceList evidence={c.reference.evidence} />
          </Card>
        )}
      </div>
    </EvidenceProvider>
  );
}

export default function RunDetailPage() {
  const { runId = "" } = useParams();
  const run = useEvaluation(runId);
  const doctors = useDoctors();
  const [sel, setSel] = useState<string | null>(null);

  if (run.isLoading) return <Spinner label="Loading run…" />;
  if (run.isError) return <ErrorBox error={run.error} onRetry={() => run.refetch()} />;
  const r = run.data!;
  const docs = doctors.data ?? [];
  const current = r.cases.find((c) => c.case_id === sel) ?? r.cases[0];
  const k = r.report?.mean_fleiss_kappa;

  return (
    <div className="space-y-6">
      <header className="space-y-3">
        <Link to="/evaluate" className="text-sm text-blue-600 hover:underline">← Doctor Panel</Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="font-mono text-xl font-semibold">{r.run_id}</h1>
          <RunStatusBadge status={r.status} />
          <span className="text-sm text-slate-600">Cost so far {usd(r.usage.est_cost_usd)} · {r.usage.calls} calls</span>
        </div>
        <ProgressBar done={r.progress.done} total={r.progress.total} />
        {r.errors.length > 0 && (
          <ul className="list-disc rounded-md border border-amber-200 bg-amber-50 p-3 pl-8 text-sm text-amber-900">
            {r.errors.map((e) => <li key={e}>{e}</li>)}
          </ul>
        )}
      </header>

      {r.report ? (
        <>
          <div className="grid gap-6 xl:grid-cols-3">
            <Card title="Leaderboard" className="xl:col-span-2">
              <Leaderboard rows={r.report.leaderboard} doctors={docs} />
            </Card>
            <Card title="Composite score">
              <CompositeChart rows={r.report.leaderboard} doctors={docs} />
            </Card>
          </div>
          <div className="grid gap-6 lg:grid-cols-3">
            <Card title="Agreement between doctors" className="lg:col-span-2">
              <AgreementHeatmap matrix={r.report.agreement_matrix} doctors={docs} />
            </Card>
            <div className="space-y-6">
              <Card title="Mean Fleiss κ">
                <p className="font-serif text-5xl tabular-nums">{num(k, 2)}</p>
                {k != null && <p className="text-sm text-slate-600">{kappaLabel(k)} agreement</p>}
              </Card>
              <Card title="Most contested actions">
                <ContestedList items={r.report.most_contested_actions} />
              </Card>
            </div>
          </div>
        </>
      ) : (
        <Card><Spinner label="Results appear here when the run finishes…" /></Card>
      )}

      <Card title="Per-case comparison">
        <div className="mb-4 flex flex-wrap gap-2">
          {r.cases.map((c) => (
            <button
              key={c.case_id}
              onClick={() => setSel(c.case_id)}
              className={clsx(
                "flex items-center gap-2 rounded-full border px-3 py-1 text-sm",
                current?.case_id === c.case_id ? "border-slate-900 bg-slate-900 text-paper" : "border-slate-300 hover:bg-slate-50",
              )}
            >
              <span className={`h-2 w-2 rounded-full ${DOT[c.status]}`} aria-label={c.status} />
              {c.case_label}
            </button>
          ))}
        </div>
        {current ? <CaseComparison c={current} doctors={docs} /> : <p className="text-sm text-slate-500">No cases in this run.</p>}
      </Card>
    </div>
  );
}
