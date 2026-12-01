import clsx from "clsx";
import type { Doctor, LeaderboardRow } from "../api/types";
import { fmtDays, num, pct } from "../lib/format";
import { DoctorBadge } from "./DoctorBadge";
import { InfoTip } from "./InfoTip";

const HELP: Record<string, string> = {
  "Judge": "Blinded judge's overall score (1–5), averaged across cases. The judge doesn't know which doctor wrote the plan.",
  "F1 ref": "Overlap with the reference plan's actions (0–1). 1 = recommends exactly the same actions as the evidence-based reference.",
  "F1 gold": "Overlap with gold-standard actions labelled by the data team (0–1). Blank when a case has no gold labels.",
  "Cites valid": "Share of citations whose quoted text really appears in the cited paper. Low values mean made-up or misquoted evidence.",
  "Dx-lang hits": "Times the plan used diagnostic language, such as 'you have diabetes'. Should be 0: this tool must not diagnose.",
  "Avg actions": "Average number of recommended actions per case. Very high can mean over-testing; very low can mean missed care.",
  "Median timeframe": "Typical time until the plan's actions are due. Shorter = more urgent follow-up."
};

const COMPOSITE_HELP =
  "Composite = mean of: judge overall / 5 (dropped if the judge is off), F1 vs reference, citation validity, and 1 − min(1, diagnostic-language hits / cases).";

export function Leaderboard({ rows, doctors }: { rows: LeaderboardRow[]; doctors: Doctor[] }) {
  const color = (id: string) => doctors.find((d) => d.doctor_id === id)?.color ?? "#a29d94";
  const sorted = [...rows].sort((a, b) => b.composite - a.composite);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[980px] text-sm [&_td]:whitespace-nowrap">
        <thead className="text-left text-xs uppercase text-slate-500">
          <tr>
            <th className="py-2 pr-2 font-medium">#</th>
            <th className="py-2 pr-3 font-medium">Doctor</th>
            <th className="w-40 py-2 pr-3 font-medium">
              <InfoTip tip={COMPOSITE_HELP} align="left">Composite</InfoTip>
            </th>
            <th className="py-2 pr-3 text-right font-medium"><InfoTip tip={HELP["Judge"]}>Judge</InfoTip></th>
            <th className="py-2 pr-3 text-right font-medium"><InfoTip tip={HELP["F1 ref"]}>F1 ref</InfoTip></th>
            <th className="py-2 pr-3 text-right font-medium"><InfoTip tip={HELP["F1 gold"]}>F1 gold</InfoTip></th>
            <th className="py-2 pr-3 text-right font-medium"><InfoTip tip={HELP["Cites valid"]}>Cites valid</InfoTip></th>
            <th className="py-2 pr-3 text-right font-medium"><InfoTip tip={HELP["Dx-lang hits"]}>Dx-lang hits</InfoTip></th>
            <th className="py-2 pr-3 text-right font-medium"><InfoTip tip={HELP["Avg actions"]}>Avg actions</InfoTip></th>
            <th className="py-2 font-medium"><InfoTip tip={HELP["Median timeframe"]}>Median timeframe</InfoTip></th>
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
