import clsx from "clsx";
import type { Doctor, LeaderboardRow } from "../api/types";
import { fmtDays, num, pct } from "../lib/format";
import { DoctorBadge } from "./DoctorBadge";

const COMPOSITE_HELP =
  "Composite = mean of: judge overall / 5 (dropped if the judge is off), F1 vs reference, citation validity, and 1 − min(1, diagnostic-language hits / cases).";

export function Leaderboard({ rows, doctors }: { rows: LeaderboardRow[]; doctors: Doctor[] }) {
  const color = (id: string) => doctors.find((d) => d.doctor_id === id)?.color ?? "#a29d94";
  const sorted = [...rows].sort((a, b) => b.composite - a.composite);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[820px] text-sm">
        <thead className="text-left text-xs uppercase text-slate-500">
          <tr>
            <th className="py-2 pr-2 font-medium">#</th>
            <th className="py-2 pr-3 font-medium">Doctor</th>
            <th className="w-48 py-2 pr-3 font-medium">
              Composite{" "}
              <span title={COMPOSITE_HELP} aria-label={COMPOSITE_HELP} className="cursor-help rounded-full bg-slate-200 px-1.5 text-[10px] text-slate-600">
                i
              </span>
            </th>
            <th className="py-2 pr-3 text-right font-medium">Judge</th>
            <th className="py-2 pr-3 text-right font-medium">F1 ref</th>
            <th className="py-2 pr-3 text-right font-medium">F1 gold</th>
            <th className="py-2 pr-3 text-right font-medium">Cites valid</th>
            <th className="py-2 pr-3 text-right font-medium">Dx-lang hits</th>
            <th className="py-2 pr-3 text-right font-medium">Avg actions</th>
            <th className="py-2 font-medium">Median timeframe</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((r, i) => (
            <tr key={r.doctor_id} className="border-t border-slate-100">
              <td className="py-2 pr-2 font-bold text-slate-500">{i + 1}</td>
              <td className="py-2 pr-3"><DoctorBadge doctor={{ name: r.name, color: color(r.doctor_id) }} /></td>
              <td className="py-2 pr-3">
                <div className="flex items-center gap-2">
                  <div className="h-3 flex-1 rounded bg-slate-100">
                    <div className="h-full rounded" style={{ width: `${r.composite * 100}%`, background: color(r.doctor_id) }} />
                  </div>
                  <span className="w-10 text-right tabular-nums font-semibold">{num(r.composite, 2)}</span>
                </div>
              </td>
              <td className="py-2 pr-3 text-right tabular-nums">{r.judge_overall == null ? "—" : `${num(r.judge_overall)} / 5`}</td>
              <td className="py-2 pr-3 text-right tabular-nums">{num(r.f1_vs_reference, 2)}</td>
              <td className="py-2 pr-3 text-right tabular-nums">{num(r.f1_vs_expected, 2)}</td>
              <td className="py-2 pr-3 text-right tabular-nums">{pct(r.citation_validity)}</td>
              <td className={clsx("py-2 pr-3 text-right tabular-nums", r.diagnostic_language_hits > 0 && "font-bold text-red-600")}>
                {r.diagnostic_language_hits}
              </td>
              <td className="py-2 pr-3 text-right tabular-nums">{num(r.mean_actions)}</td>
              <td className="py-2">{r.median_timeframe_days == null ? "—" : fmtDays(r.median_timeframe_days)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
