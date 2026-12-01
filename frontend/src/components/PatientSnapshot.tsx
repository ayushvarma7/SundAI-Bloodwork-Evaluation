import { useState } from "react";
import { Hba1cTrend } from "./Hba1cTrend";
import { Link } from "react-router-dom";
import { useCase } from "../api/hooks";
import { isFeatured } from "../lib/caseFilter";
import { fmtDate } from "../lib/format";
import { labStatus, STATUS_CHIP, STATUS_LABEL } from "../lib/labRanges";
import { seriesOf } from "../lib/series";

const SEX: Record<string, string> = { M: "Male", F: "Female", unknown: "—" };
const LAB_LABEL: Record<string, string> = {
  hba1c: "HbA1c", fasting_glucose: "Fasting glucose", ldl_c: "LDL", hdl_c: "HDL",
  triglycerides: "Triglycerides", total_cholesterol: "Total chol.", egfr: "eGFR", uacr: "UACR", creatinine: "Creatinine",
};

function Vital({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="font-semibold tabular-nums text-slate-900">{value}</p>
    </div>
  );
}

/** Patient card with visit stepping; keeps the trend chart in sync. */
export function PatientPanel({ caseId }: { caseId: string }) {
  const [view, setView] = useState(caseId);
  return (
    <section className="space-y-4">
      <PatientSnapshot caseId={view} onStep={setView} />
      <Hba1cTrend caseId={view} />
    </section>
  );
}

/** Who the patient is: label, vitals and colour-coded lab values for one case. */
export function PatientSnapshot({ caseId, onStep }: { caseId: string; onStep?: (caseId: string) => void }) {
  const q = useCase(caseId);
  if (!q.data) return null;
  const c = q.data;
  const p = c.patient;
  const ser = seriesOf(c.case_id, c.label, (c.extra as { n_visits?: number }).n_visits);
  const bp = p.sbp != null && p.dbp != null ? `${Math.round(p.sbp)}/${Math.round(p.dbp)}` : "—";
  return (
    <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <p className="text-xs uppercase tracking-wide text-slate-500">Patient</p>
          <h3 className="font-serif text-2xl text-slate-900">
            {isFeatured(c) && <span className="mr-1.5 text-amber-500">★</span>}
            {c.label}
          </h3>
        </div>
        <div className="flex items-center gap-3">
          {ser && (
            <Link to={`/journey/${ser.id}`} className="rounded-full bg-green-50 px-3 py-1 text-xs font-medium text-green-800 ring-1 ring-green-200 hover:bg-green-100">
              View journey →
            </Link>
          )}
          {c.panel_date && <p className="text-sm text-slate-500">Panel {fmtDate(c.panel_date)}</p>}
          {ser && onStep && (
            <div className="flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 p-0.5">
              <button
                type="button"
                disabled={ser.visit <= 1}
                onClick={() => onStep(ser.caseIdFor(ser.visit - 1))}
                aria-label="Previous visit"
                className="h-7 w-7 rounded-full text-slate-700 hover:bg-white disabled:opacity-30"
              >
                ‹
              </button>
              <span className="px-1 text-xs tabular-nums text-slate-600">Visit {ser.visit}/{ser.total}</span>
              <button
                type="button"
                disabled={ser.visit >= ser.total}
                onClick={() => onStep(ser.caseIdFor(ser.visit + 1))}
                aria-label="Next visit"
                className="h-7 w-7 rounded-full text-slate-700 hover:bg-white disabled:opacity-30"
              >
                ›
              </button>
            </div>
          )}
        </div>
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
        <Vital label="Age" value={p.age != null ? `${Math.round(p.age)}` : "—"} />
        <Vital label="Sex" value={SEX[p.sex] ?? p.sex} />
        <Vital label="BMI" value={p.bmi != null ? p.bmi.toFixed(1) : "—"} />
        <Vital label="Blood pressure" value={bp} />
        <Vital label="Waist" value={p.waist_cm != null ? `${p.waist_cm} cm` : "—"} />
        <Vital label="Smoker" value={p.smoker} />
        <Vital label="Diabetes dx" value={p.has_diabetes == null ? "—" : p.has_diabetes ? "Yes" : "No"} />
      </div>
      {c.labs.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {c.labs.map((l) => {
            const st = labStatus(l.name, l.value);
            return (
            <span key={l.name} title={STATUS_LABEL[st]} className={`rounded-full px-2.5 py-1 text-xs ${STATUS_CHIP[st]}`}>
              {LAB_LABEL[l.name] ?? l.name} <b className="tabular-nums">{l.value}</b> {l.unit}
            </span>
            );
          })}
        </div>
      )}
      {p.medications.length > 0 && <p className="text-sm text-slate-600">Medications: {p.medications.join(", ")}</p>}
    </div>
  );
}
