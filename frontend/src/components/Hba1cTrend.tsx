import { useQueries } from "@tanstack/react-query";
import clsx from "clsx";
import { useState } from "react";
import { Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api/client";
import { useCase } from "../api/hooks";
import type { PatientCase } from "../api/types";
import { fmtDate } from "../lib/format";

const UP = { line: "#b5543c", fill: "#b5543c", glow: "rgba(181,84,60,0.45)", label: "Rising", chip: "bg-red-50 text-red-800" };
const DOWN = { line: "#346a50", fill: "#346a50", glow: "rgba(52,106,80,0.40)", label: "Falling", chip: "bg-green-50 text-green-800" };
const FLAT = { line: "#77736c", fill: "#77736c", glow: "rgba(119,115,108,0.30)", label: "Stable", chip: "bg-slate-100 text-slate-700" };

const METRICS = {
  hba1c: { label: "HbA1c", unit: "%", step: 1, lines: [[5.7, "Prediabetes 5.7%", "#c08a3e"], [6.5, "Diabetes 6.5%", "#b5543c"]], pad: 0.3, floor: [5.2, 6.6] },
  fasting_glucose: { label: "Fasting glucose", unit: " mg/dL", step: 0, lines: [[100, "Impaired 100", "#c08a3e"], [126, "Diabetes 126", "#b5543c"]], pad: 8, floor: [90, 130] },
  ldl_c: { label: "LDL", unit: " mg/dL", step: 0, lines: [[130, "Borderline 130", "#c08a3e"], [160, "High 160", "#b5543c"]], pad: 10, floor: [100, 165] },
} as const;
type Metric = keyof typeof METRICS;

const valueOf = (c: PatientCase, m: Metric) => c.labs.find((l) => l.name === m)?.value ?? null;

/** HbA1c across every visit in this patient's series. Red with a red glow if rising, green if falling. */
export function Hba1cTrend({ caseId }: { caseId: string }) {
  const [metric, setMetric] = useState<Metric>("hba1c");
  const M = METRICS[metric];
  const cur = useCase(caseId);
  const extra = (cur.data?.extra ?? {}) as { series_id?: string; n_visits?: number; visit?: number };
  const ids = extra.series_id && extra.n_visits ? Array.from({ length: extra.n_visits }, (_, i) => `${extra.series_id}-v${i + 1}`) : [caseId];
  const visits = useQueries({
    queries: ids.map((id) => ({ queryKey: ["case", id], queryFn: () => api<PatientCase>(`/api/cases/${encodeURIComponent(id)}`), enabled: !!cur.data })),
  });
  const data = visits
    .map((q, i) => (q.data ? { visit: `Visit ${i + 1}`, date: q.data.panel_date, a1c: valueOf(q.data, metric), current: q.data.case_id === caseId } : null))
    .filter((d): d is NonNullable<typeof d> => !!d && d.a1c != null);
  if (data.length < 2) return null;

  const delta = data[data.length - 1].a1c! - data[0].a1c!;
  const flatBand = metric === "hba1c" ? 0.05 : 2;
  const s = delta > flatBand ? UP : delta < -flatBand ? DOWN : FLAT;
  const gid = `trend-${metric}-${caseId}`;
  const vals = data.map((d) => d.a1c!);
  const lo = Math.floor(Math.min(...vals, M.floor[0]) - M.pad), hi = Math.ceil(Math.max(...vals, M.floor[1]) + M.pad);
  const fmt = (v: number) => `${M.step ? v.toFixed(M.step) : Math.round(v)}${M.unit}`;

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <p className="text-xs uppercase tracking-wide text-slate-500">{M.label} over time</p>
          <p className="font-serif text-2xl text-slate-900">
            {fmt(data[0].a1c!)} → {fmt(data[data.length - 1].a1c!)}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-full border border-slate-200 bg-slate-50 p-0.5 text-xs">
            {(Object.keys(METRICS) as Metric[]).map((k) => (
              <button
                key={k}
                type="button"
                onClick={() => setMetric(k)}
                className={clsx("rounded-full px-3 py-1", metric === k ? "bg-white font-semibold text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900")}
              >
                {METRICS[k].label}
              </button>
            ))}
          </div>
          <span className={`rounded-full px-3 py-1 text-sm font-medium ${s.chip}`}>
            {s.label} {delta > 0 ? "▲" : delta < 0 ? "▼" : "■"} {M.step ? Math.abs(delta).toFixed(1) : Math.round(Math.abs(delta))}{metric === "hba1c" ? " pts" : M.unit}
          </span>
        </div>
      </div>
      <div className="h-56">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 12, right: 16, bottom: 0, left: -12 }}>
            <defs>
              <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={s.fill} stopOpacity={0.28} />
                <stop offset="100%" stopColor={s.fill} stopOpacity={0} />
              </linearGradient>
              <filter id={`${gid}-glow`} filterUnits="userSpaceOnUse" x="-50" y="-50" width="3000" height="1000">
                <feDropShadow dx="0" dy="6" stdDeviation="6" floodColor={s.glow} />
              </filter>
            </defs>
            <CartesianGrid stroke="#e4dcd4" strokeDasharray="3 4" vertical={false} />
            <XAxis dataKey="visit" tick={{ fill: "#77736c", fontSize: 12 }} axisLine={{ stroke: "#e4dcd4" }} tickLine={false} />
            <YAxis domain={[lo, hi]} tick={{ fill: "#77736c", fontSize: 12 }} axisLine={false} tickLine={false} unit={metric === "hba1c" ? "%" : ""} />
            {M.lines.map(([y, label, color]) => (
              <ReferenceLine key={label} y={y} stroke={color} strokeDasharray="4 4" label={{ value: label, position: "insideTopLeft", fill: color, fontSize: 11 }} />
            ))}
            <Tooltip
              contentStyle={{ background: "#fffaf7", border: "1px solid #e4dcd4", borderRadius: 10, fontSize: 12 }}
              formatter={(v) => [fmt(Number(v)), M.label]}
              labelFormatter={(l, p) => `${l}${p?.[0]?.payload?.date ? ` · ${fmtDate(p[0].payload.date)}` : ""}`}
            />
            <Area
              type="monotone"
              dataKey="a1c"
              stroke={s.line}
              strokeWidth={3}
              fill={`url(#${gid})`}
              filter={`url(#${gid}-glow)`}
              dot={(p) => (
                <circle key={p.index} cx={p.cx} cy={p.cy} r={p.payload.current ? 6 : 4} fill={p.payload.current ? s.line : "#fffaf7"} stroke={s.line} strokeWidth={2} />
              )}
              activeDot={{ r: 6, fill: s.line, stroke: "#fffaf7", strokeWidth: 2 }}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
