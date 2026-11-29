import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { useAnalysis, useAnalyze, useCase } from "../api/hooks";
import type { Analysis } from "../api/types";
import { ActionList } from "../components/ActionList";
import { Badge } from "../components/Badge";
import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import { ErrorBox } from "../components/ErrorBox";
import { EvidenceProvider } from "../components/EvidenceDrawer";
import { EvidenceList } from "../components/EvidenceList";
import { FindingList } from "../components/FindingList";
import { LabTable } from "../components/LabTable";
import { PatientView } from "../components/PatientView";
import { Spinner } from "../components/Spinner";
import { Tabs } from "../components/Tabs";
import { ACTION_LABEL, TARGET_LABEL } from "../lib/constants";
import { fmtDate, fmtDays, pct } from "../lib/format";

function useElapsed(running: boolean) {
  const [s, setS] = useState(0);
  useEffect(() => {
    if (!running) return;
    const start = Date.now();
    const t = setInterval(() => setS(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => { clearInterval(t); setS(0); };
  }, [running]);
  return s;
}

type Tab = "doctor" | "patient" | "evidence";

function AnalysisView({ a, onRerun, rerunning }: { a: Analysis; onRerun: () => void; rerunning: boolean }) {
  const [tab, setTab] = useState<Tab>("doctor");
  const v = a.validation;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Tabs<Tab>
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "doctor", label: "Doctor view" },
            { id: "patient", label: "Patient view" },
            { id: "evidence", label: `Evidence used (${a.evidence.length})` },
          ]}
        />
        <button onClick={onRerun} disabled={rerunning} className="rounded-md px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-100 disabled:opacity-50">
          {rerunning ? "Re-running…" : "↻ Re-run"}
        </button>
      </div>

      {tab === "doctor" && (
        <>
          <Card title="Summary">
            <p className="text-slate-800">{a.plan.summary}</p>
          </Card>
          <Card title="Recommended actions">
            <ActionList actions={a.plan.actions} />
          </Card>
          <Card title="Findings">
            <FindingList findings={a.plan.findings} />
          </Card>
          {a.plan.uncertainty_notes && (
            <Card title="Uncertainty">
              <p className="text-sm text-slate-700">{a.plan.uncertainty_notes}</p>
            </Card>
          )}
          <div className="flex flex-wrap items-center gap-3 text-sm text-slate-600">
            <span>Citations valid: <b>{pct(v.citation_validity)}</b></span>
            <span>·</span>
            <span>Actions cited: <b>{pct(v.citation_coverage)}</b></span>
            {v.diagnostic_language_hits.length > 0 && (
              <Badge color="red" title={v.diagnostic_language_hits.join("\n")}>
                Diagnostic language detected
              </Badge>
            )}
            <span className="ml-auto text-xs text-slate-400">{a.model} · {fmtDate(a.created_at)}</span>
          </div>
        </>
      )}
      {tab === "patient" && <PatientView plan={a.plan} />}
      {tab === "evidence" && <EvidenceList evidence={a.evidence} />}
    </div>
  );
}

export default function CaseDetailPage() {
  const { caseId = "" } = useParams();
  const kase = useCase(caseId);
  const analysis = useAnalysis(caseId);
  const analyze = useAnalyze(caseId);
  const elapsed = useElapsed(analyze.isPending);

  if (kase.isLoading) return <Spinner label="Loading case…" />;
  if (kase.isError) return <ErrorBox error={kase.error} onRetry={() => kase.refetch()} />;
  const c = kase.data!;
  const p = c.patient;
  const a = analysis.data ?? null;
  const extra = Object.entries(c.extra ?? {});

  const chips = [
    p.age != null && `${p.age} y`,
    p.sex !== "unknown" && (p.sex === "M" ? "Male" : "Female"),
    p.bmi != null && `BMI ${p.bmi}`,
    p.sbp != null && p.dbp != null && `BP ${p.sbp}/${p.dbp}`,
  ].filter(Boolean) as string[];

  return (
    <EvidenceProvider evidence={a?.evidence}>
      <div className="space-y-6">
        <header>
          <h1 className="text-2xl font-bold">{c.label}</h1>
          <p className="mt-1 text-sm text-slate-500">
            {c.source} · {c.panel_date ? `Panel ${fmtDate(c.panel_date)}` : "No panel date: due dates count from today"}
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {chips.map((t) => <Badge key={t}>{t}</Badge>)}
            {p.has_diabetes && <Badge color="violet">Known diabetes</Badge>}
          </div>
        </header>

        <div className="grid gap-6 lg:grid-cols-3">
          <aside className="min-w-0 space-y-4">
            <Card title="Labs">
              <LabTable labs={c.labs} findings={a?.plan.findings} />
            </Card>
            {extra.length > 0 && (
              <Card>
                <details>
                  <summary className="cursor-pointer text-sm font-semibold text-slate-800">Additional fields ({extra.length})</summary>
                  <dl className="mt-2 space-y-1 text-sm">
                    {extra.map(([k, v]) => (
                      <div key={k} className="flex gap-2">
                        <dt className="shrink-0 font-mono text-xs text-slate-500">{k}</dt>
                        <dd className="break-all">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
                      </div>
                    ))}
                  </dl>
                </details>
              </Card>
            )}
            {c.expected_actions && c.expected_actions.length > 0 && (
              <Card title="Expected actions (gold)">
                <ul className="space-y-1 text-sm">
                  {c.expected_actions.map((e, i) => (
                    <li key={i}>
                      {ACTION_LABEL[e.action_type]} · {TARGET_LABEL[e.target]} · <span className="text-slate-500">{fmtDays(e.timeframe_days)}</span>
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          </aside>

          <section className="min-w-0 lg:col-span-2">
            {analysis.isLoading && <Spinner label="Checking for an existing analysis…" />}
            {analysis.isError && <ErrorBox error={analysis.error} onRetry={() => analysis.refetch()} />}
            {analyze.isError && <div className="mb-4"><ErrorBox error={analyze.error} /></div>}
            {analysis.isSuccess && !a && (
              analyze.isPending ? (
                <Card><Spinner label={`Retrieving evidence and writing plan… (up to a minute) · ${elapsed}s`} /></Card>
              ) : (
                <EmptyState
                  title="Not analyzed yet"
                  text="Retrieve evidence from the paper library and write a ranked, cited follow-up plan."
                  action={
                    <button onClick={() => analyze.mutate()} className="rounded-md bg-blue-600 px-4 py-2 font-medium text-white hover:bg-blue-700">
                      Analyze with evidence
                    </button>
                  }
                />
              )
            )}
            {a && <AnalysisView a={a} onRerun={() => analyze.mutate()} rerunning={analyze.isPending} />}
          </section>
        </div>
      </div>
    </EvidenceProvider>
  );
}
