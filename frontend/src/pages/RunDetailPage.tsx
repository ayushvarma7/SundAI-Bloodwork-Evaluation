import clsx from "clsx";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useClinicianReview, useDoctors, useEvaluation } from "../api/hooks";
import type { CaseResult, Doctor } from "../api/types";
import { AgreementHeatmap, kappaLabel } from "../components/AgreementHeatmap";
import { BookmarkStar } from "../components/BookmarkStar";
import { Card } from "../components/Card";
import { CLINICIAN_COLOR, ClinicianReviewCard, reviewToPlan } from "../components/ClinicianReview";
import { ShareButton } from "../components/ShareButton";
import { CompositeChart } from "../components/CompositeChart";
import { ContestedList } from "../components/ContestedList";
import { DisagreementExplainer } from "../components/DisagreementExplainer";
import { DisagreementTable } from "../components/DisagreementTable";
import { SafetyPanel } from "../components/SafetyPanel";
import { ErrorBox } from "../components/ErrorBox";
import { EvidenceProvider } from "../components/EvidenceDrawer";
import { EvidenceList } from "../components/EvidenceList";
import { InfoTip } from "../components/InfoTip";
import { JudgeTable } from "../components/JudgeTable";
import { Leaderboard } from "../components/Leaderboard";
import { PatientPanel } from "../components/PatientSnapshot";
import { PatientView } from "../components/PatientView";
import { PlanColumn } from "../components/PlanColumn";
import { ProgressBar } from "../components/ProgressBar";
import { RunStatusBadge } from "../components/RunStatusBadge";
import { PageSkeleton } from "../components/Skeleton";
import { Spinner } from "../components/Spinner";
import { actionKeyLabel } from "../lib/constants";
import { fmtDate, num, pct, usd } from "../lib/format";
import { useViewMode } from "../lib/viewMode";

const DOT: Record<CaseResult["status"], string> = {
  pending: "bg-slate-400",
  running: "bg-blue-500 animate-pulse",
  done: "bg-green-500",
  error: "bg-red-500",
};

function Metric({ label, value, tip }: { label: string; value: string; tip: string }) {
  return (
    <div className="rounded-lg bg-slate-50 px-4 py-2">
      <p className="text-xs text-slate-500"><InfoTip tip={tip} align="left">{label}</InfoTip></p>
      <p className="text-lg font-bold tabular-nums">{value}</p>
    </div>
  );
}

function CaseComparison({ c, doctors, runId }: { c: CaseResult; doctors: Doctor[]; runId: string }) {
  const clin = useClinicianReview(runId, c.case_id).data ?? null;
  if (c.status === "pending" || c.status === "running")
    return <Spinner label="Doctors are writing plans…" />;
  if (c.status === "error") return <ErrorBox error={c.error ?? "Case failed"} />;
  const m = c.metrics;
  const docOrder = doctors.filter((d) => c.doctor_plans.some((p) => p.doctor_id === d.doctor_id));
  const scores = (c.judge ?? []).map((j) => j.overall);
  const top = scores.length ? Math.max(...scores) : null;
  // crown only a clear winner (not when everyone ties)
  const best = top != null && scores.filter((x) => x === top).length < scores.length ? top : null;
  return (
    <EvidenceProvider evidence={c.reference?.evidence}>
      <div className="space-y-4">
        {m && (
          <div className="flex flex-wrap gap-3">
            <Metric tip="How much the doctors agree on which actions to take, beyond chance. 1 = perfect, 0 = chance level, below 0 = less than chance." label="Fleiss κ" value={num(m.fleiss_kappa, 2)} />
            <Metric tip="Share of doctor pairs that picked the same action as their #1 priority." label="Top-priority agreement" value={pct(m.top_priority_agreement)} />
            <Metric tip="Gap between the earliest and latest due date the doctors gave for the same action." label="Timeframe spread" value={m.timeframe_spread_days == null ? "—" : `${m.timeframe_spread_days} days`} />
          </div>
        )}
        <div className="-mx-1 snap-x overflow-x-auto px-1 pb-3">
          <div className="flex w-max items-stretch gap-3">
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
                  best={best != null && c.judge?.find((j) => j.doctor_id === d.doctor_id)?.overall === best}
                />
              );
            })}
            {c.consensus && <PlanColumn title="Consensus" headerColor="#181917" plan={c.consensus} />}
            {clin && <PlanColumn title={`Clinician · ${clin.reviewer}`} headerColor={CLINICIAN_COLOR} plan={reviewToPlan(clin)} />}
          </div>
        </div>
        <Card title="Where the doctors disagree">
          <DisagreementTable rows={c.disagreements} doctors={docOrder} />
          <DisagreementExplainer c={c} doctors={docOrder} />
        </Card>
        <Card title="Human clinician review">
          <ClinicianReviewCard runId={runId} c={c} doctors={docOrder} />
        </Card>
        <Card title="Safety guardrails">
          <SafetyPanel c={c} doctors={docOrder} />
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
  const mode = useViewMode();

  if (run.isLoading) return <PageSkeleton label="Loading run" />;
  if (run.isError) return <ErrorBox error={run.error} onRetry={() => run.refetch()} />;
  const r = run.data!;
  const docs = doctors.data ?? [];
  const current = r.cases.find((c) => c.case_id === sel) ?? r.cases[0];
  const k = r.report?.mean_fleiss_kappa;

  return (
    <div className="space-y-6">
      <header className="space-y-3">
        <Link to="/evaluate" className="text-sm text-blue-600 hover:underline">← {mode === "patient" ? "My care plans" : "Doctor Panel"}</Link>
        <div className="flex flex-wrap items-center gap-3">
          <BookmarkStar id={r.run_id} />
          <div>
            <h1 className="font-serif text-3xl">
              {r.cases[0]?.case_label ?? "Evaluation run"}
              {r.cases.length > 1 && <span className="text-slate-500"> + {r.cases.length - 1} more</span>}
            </h1>
            <p className="font-mono text-xs text-slate-500">{r.run_id} · {fmtDate(r.created_at)}</p>
          </div>
          <RunStatusBadge status={r.status} />
          <ShareButton />
          {mode !== "patient" && <span className="text-sm text-slate-600">Cost so far {usd(r.usage.est_cost_usd)} · {r.usage.calls} calls</span>}
        </div>
        <ProgressBar done={r.progress.done} total={r.progress.total} />
        {r.errors.length > 0 && (
          <ul className="list-disc rounded-md border border-amber-200 bg-amber-50 p-3 pl-8 text-sm text-amber-900">
            {r.errors.map((e) => <li key={e}>{e}</li>)}
          </ul>
        )}
      </header>

      {current && <PatientPanel key={current.case_id} caseId={current.case_id} />}

      {mode === "patient" ? (
        <PatientRunView c={current} cases={r.cases} onPick={setSel} />
      ) : (
      <>
      {r.report ? (
        <>
          <div className="grid gap-6 xl:grid-cols-3">
            <Card title="Leaderboard" className="xl:col-span-2">
              <Leaderboard rows={r.report.leaderboard} doctors={docs} />
            </Card>
            <Card
              title={
                <InfoTip tip="One number per doctor from 0 to 1: the average of the judge's score (scaled to 0–1), overlap with the evidence-based reference plan, the share of valid citations, and a penalty for diagnostic language. Higher is better." align="left">
                  Composite score
                </InfoTip>
              }
            >
              <CompositeChart rows={r.report.leaderboard} doctors={docs} />
            </Card>
          </div>
          <div className="grid gap-6 lg:grid-cols-3">
            <Card
              title={
                <InfoTip tip="Each cell compares two doctors: the share of recommended actions they have in common (Jaccard overlap), averaged over cases. 1.00 = identical plans, 0 = nothing in common." align="left">
                  Agreement between doctors
                </InfoTip>
              }
              className="lg:col-span-2"
            >
              <AgreementHeatmap matrix={r.report.agreement_matrix} doctors={docs} />
            </Card>
            <div className="space-y-6">
              <Card
                title={
                  <InfoTip tip="How much the five doctors agree on which actions to take, beyond what chance would give, averaged over the cases in this run. 1 = perfect agreement, 0 = no better than chance, below 0 = they disagree more than chance. Above 0.6 is usually called substantial agreement." align="left">
                    Mean Fleiss κ
                  </InfoTip>
                }
              >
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
        {current ? <CaseComparison c={current} doctors={docs} runId={r.run_id} /> : <p className="text-sm text-slate-500">No cases in this run.</p>}
      </Card>
      </>
      )}
    </div>
  );
}

function PatientRunView({ c, cases, onPick }: { c?: CaseResult; cases: CaseResult[]; onPick: (id: string) => void }) {
  if (!c) return null;
  if (c.status !== "done") return <Spinner label="Your care team is reviewing your results…" />;
  const plan = c.consensus ?? c.reference?.plan ?? null;
  // Anonymous tally: how many reviewers proposed each action (no names or styles shown to patients).
  const plans = c.doctor_plans.flatMap((p) => (p.plan ? [p.plan] : []));
  const total = plans.length;
  const tally = new Map<string, number>();
  for (const p of plans) for (const k of new Set(p.actions.map((a) => `${a.action_type}:${a.target}`))) tally.set(k, (tally.get(k) ?? 0) + 1);
  const count = (k: string) => tally.get(k) ?? 0;
  const inPlan = new Set(plan?.actions.map((a) => `${a.action_type}:${a.target}`) ?? []);
  const extra = [...tally].filter(([k]) => !inPlan.has(k)).sort((a, b) => b[1] - a[1]);
  return (
    <EvidenceProvider evidence={c.reference?.evidence}>
      <div className="space-y-4">
        {cases.length > 1 && (
          <div className="flex flex-wrap gap-2">
            {cases.map((x) => (
              <button
                key={x.case_id}
                onClick={() => onPick(x.case_id)}
                className={clsx("rounded-full border px-3 py-1 text-sm", x.case_id === c.case_id ? "border-slate-900 bg-slate-900 text-paper" : "border-slate-300")}
              >
                {x.case_label}
              </button>
            ))}
          </div>
        )}
        <div className="rounded-xl border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-900">
          <b>{total} independent reviewers</b> looked at your results separately. Below is the final plan they agreed on, checked for safety
          and backed by published guidelines. The dots show how many reviewers recommended each step.
        </div>
        {plan ? (
          <PatientView plan={plan} support={(a) => (total ? { n: count(`${a.action_type}:${a.target}`), total } : null)} />
        ) : (
          <p className="text-sm text-slate-500">No plan available for this visit.</p>
        )}
        {extra.length > 0 && (
          <Card title="Also worth asking about">
            <p className="mb-3 text-sm text-slate-600">Some reviewers suggested these, but not enough agreed to put them in the final plan.</p>
            <ul className="space-y-2">
              {extra.map(([key, n]) => (
                <li key={key} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-sm">
                  <span className="text-slate-800">{actionKeyLabel(key)}</span>
                  <span className="text-xs text-amber-800">{n} of {total} reviewers</span>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
    </EvidenceProvider>
  );
}
