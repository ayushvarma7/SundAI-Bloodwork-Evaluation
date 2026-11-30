import { useQueries, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { Action, Analysis, PatientCase } from "../api/types";
import { Card } from "../components/Card";
import { ErrorBox } from "../components/ErrorBox";
import { Hba1cTrend } from "../components/Hba1cTrend";
import { PageSkeleton } from "../components/Skeleton";
import { isFeatured } from "../lib/caseFilter";
import { ACTION_LABEL, PRIORITY_STYLE, TARGET_LABEL } from "../lib/constants";
import { fmtDate, fmtDays } from "../lib/format";
import { labStatus, STATUS_CHIP } from "../lib/labRanges";

const MAX_VISITS = 8;
const enc = encodeURIComponent;
const lab = (c: PatientCase, n: string) => c.labs.find((l) => l.name === n)?.value ?? null;
/** Diabetes-range result: HbA1c ≥ 6.5% or fasting glucose ≥ 126 mg/dL. */
const diabetesRange = (c: PatientCase) => (lab(c, "hba1c") ?? 0) >= 6.5 || (lab(c, "fasting_glucose") ?? 0) >= 126;
/** The plan acted on glucose risk: any non-monitoring action aimed at glucose or prevention. */
const GLUCOSE_TARGETS = new Set(["hba1c", "fasting_glucose", "ogtt", "diabetes_prevention_program", "glucose_lowering_medication", "endocrinology", "diet", "physical_activity", "weight_bmi"]);
const actsOnGlucose = (a: Action) => GLUCOSE_TARGETS.has(a.target) && a.action_type !== "MONITOR" && a.action_type !== "NO_ACTION";
const months = (a: string, b: string) => Math.round((new Date(b).getTime() - new Date(a).getTime()) / (1000 * 60 * 60 * 24 * 30.4));

export default function JourneyPage() {
  const { seriesId = "" } = useParams();
  const qc = useQueryClient();
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);

  // Probe up to MAX_VISITS; a 404 means the series has ended.
  const ids = Array.from({ length: MAX_VISITS }, (_, i) => `${seriesId}-v${i + 1}`);
  const cases = useQueries({
    queries: ids.map((id) => ({
      queryKey: ["case", id],
      retry: false,
      queryFn: async () => {
        try {
          return await api<PatientCase>(`/api/cases/${enc(id)}`);
        } catch (e) {
          if (e instanceof ApiError && e.status === 404) return null;
          throw e;
        }
      },
    })),
  });
  const visits = cases.map((q) => q.data).filter((c): c is PatientCase => !!c);
  const analyses = useQueries({
    queries: visits.map((v) => ({
      queryKey: ["analysis", v.case_id],
      retry: false,
      queryFn: async () => {
        try {
          return await api<Analysis>(`/api/cases/${enc(v.case_id)}/analysis`);
        } catch (e) {
          if (e instanceof ApiError && e.status === 404) return null;
          throw e;
        }
      },
    })),
  });

  if (cases.some((q) => q.isLoading)) return <PageSkeleton label="Loading journey" />;
  if (!visits.length) return <ErrorBox error={`No visits found for ${seriesId}. Journeys exist for synthetic multi-visit patients.`} />;

  const plans = analyses.map((q) => q.data ?? null);
  const missing = visits.filter((_, i) => !plans[i]);
  const analyzeAll = async () => {
    setErr(null);
    try {
      for (const v of missing) {
        setBusy(v.case_id);
        const a = await api<Analysis>(`/api/cases/${enc(v.case_id)}/analyze`, { method: "POST" });
        qc.setQueryData(["analysis", v.case_id], a);
      }
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(null);
      qc.invalidateQueries({ queryKey: ["cases"] });
    }
  };

  const dxIdx = visits.findIndex(diabetesRange);
  const flagIdx = plans.findIndex((p) => !!p?.plan.actions.some(actsOnGlucose));
  const first = visits[0];
  const head = first.label.replace(/\s*·\s*visit.*$/, "");
  const early = flagIdx >= 0 && (dxIdx < 0 || flagIdx < dxIdx);
  const lead = early && dxIdx >= 0 && visits[flagIdx].panel_date && visits[dxIdx].panel_date ? months(visits[flagIdx].panel_date!, visits[dxIdx].panel_date!) : null;

  return (
    <div className="space-y-6">
      <header className="space-y-2">
        <Link to={`/cases/${first.case_id}`} className="text-sm text-blue-600 hover:underline">← Visit 1</Link>
        <p className="text-xs uppercase tracking-wide text-slate-500">Patient journey · {visits.length} visits</p>
        <h1 className="font-serif text-4xl">
          {isFeatured(first) && <span className="mr-2 text-amber-500">★</span>}
          {head}
        </h1>
        {typeof first.notes === "string" && <p className="max-w-3xl text-sm text-slate-600">{first.notes.replace(/^SYNTHETIC\.\s*/, "")}</p>}
      </header>

      {/* The headline answer: would following the advice have caught it earlier? */}
      <div
        className={clsx(
          "rounded-2xl border p-5",
          missing.length === visits.length ? "border-slate-200 bg-white" : early ? "border-green-200 bg-green-50" : dxIdx >= 0 ? "border-red-200 bg-red-50" : "border-slate-200 bg-white",
        )}
      >
        {missing.length === visits.length ? (
          <p className="text-slate-700">Analyze the visits to see when the recommendations first acted on this patient's glucose.</p>
        ) : early ? (
          <>
            <p className="font-serif text-2xl text-green-900">
              Flagged at visit {flagIdx + 1}
              {dxIdx >= 0 ? (lead != null ? `, ${lead} months before the diabetes-range result` : ", before the diabetes-range result") : ", and it never reached the diabetes range"}
            </p>
            <p className="mt-1 text-sm text-green-900/80">
              At visit {flagIdx + 1} (HbA1c {lab(visits[flagIdx], "hba1c") ?? "—"}%) the plan already recommended acting on glucose.
              {dxIdx >= 0 && ` The diabetes-range result came at visit ${dxIdx + 1} (HbA1c ${lab(visits[dxIdx], "hba1c") ?? "—"}%).`}
            </p>
          </>
        ) : dxIdx >= 0 ? (
          <p className="font-serif text-2xl text-red-900">Not flagged before the diabetes-range result at visit {dxIdx + 1}</p>
        ) : (
          <p className="font-serif text-2xl text-slate-800">No glucose action needed so far: values stayed below the diabetes range</p>
        )}
        {missing.length > 0 && (
          <button
            type="button"
            onClick={analyzeAll}
            disabled={!!busy}
            className="mt-3 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-paper disabled:opacity-50"
          >
            {busy ? `Analyzing ${busy.split("-").pop()}…` : `Analyze ${missing.length} remaining visit${missing.length === 1 ? "" : "s"}`}
          </button>
        )}
        {!!err && <div className="mt-3"><ErrorBox error={err} /></div>}
      </div>

      <Hba1cTrend caseId={first.case_id} />

      <Card title="Visit by visit">
        <ol className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          {visits.map((v, i) => {
            const a = plans[i];
            const phase = (v.extra as { phase?: string }).phase;
            const acts = a ? [...a.plan.actions].sort((x, y) => x.rank - y.rank).slice(0, 3) : [];
            return (
              <li
                key={v.case_id}
                className={clsx(
                  "relative rounded-xl border bg-white p-4",
                  i === flagIdx && early ? "border-green-300 ring-2 ring-green-100" : i === dxIdx ? "border-red-300 ring-2 ring-red-100" : "border-slate-200",
                )}
              >
                <div className="flex items-baseline justify-between">
                  <Link to={`/cases/${v.case_id}`} className="font-semibold text-slate-900 hover:underline">Visit {i + 1}</Link>
                  <span className="text-xs text-slate-500">{v.panel_date ? fmtDate(v.panel_date) : ""}</span>
                </div>
                {phase && <p className="text-xs uppercase tracking-wide text-slate-500">{phase.replace(/_/g, " ")}</p>}
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {(["hba1c", "fasting_glucose"] as const).map((n) => {
                    const val = lab(v, n);
                    return val == null ? null : (
                      <span key={n} className={`rounded-full px-2 py-0.5 text-xs ${STATUS_CHIP[labStatus(n, val)]}`}>
                        {n === "hba1c" ? "HbA1c" : "FPG"} <b>{val}</b>
                      </span>
                    );
                  })}
                </div>
                {i === flagIdx && early && <p className="mt-2 text-xs font-semibold text-green-800">● First glucose action</p>}
                {i === dxIdx && <p className="mt-2 text-xs font-semibold text-red-700">● Diabetes-range result</p>}
                <div className="mt-3 border-t border-slate-100 pt-3">
                  {a ? (
                    <ul className="space-y-1.5 text-xs">
                      {acts.map((x) => (
                        <li key={x.rank} className="flex gap-2">
                          <span className={`mt-1 h-2 w-2 shrink-0 rounded-full ${PRIORITY_STYLE[x.priority].dot}`} />
                          <span>
                            <b>{ACTION_LABEL[x.action_type]}</b> · {TARGET_LABEL[x.target]} <span className="text-slate-500">{fmtDays(x.timeframe_days)}</span>
                          </span>
                        </li>
                      ))}
                      {a.plan.actions.length > 3 && <li className="text-slate-400">+{a.plan.actions.length - 3} more</li>}
                    </ul>
                  ) : (
                    <p className="text-xs italic text-slate-400">{busy === v.case_id ? "Analyzing…" : "Not analyzed yet"}</p>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      </Card>
    </div>
  );
}
