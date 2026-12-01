import { useQueries } from "@tanstack/react-query";
import { api } from "../api/client";
import type { PatientCase } from "../api/types";
import { seriesOf } from "../lib/series";

const a1c = (c?: PatientCase) => c?.labs.find((l) => l.name === "hba1c")?.value ?? null;

/** ▲ red / ▼ green: HbA1c direction from the first to the last visit of a synthetic series. */
export function TrendArrow({ caseId, label }: { caseId: string; label: string }) {
  const ser = seriesOf(caseId, label);
  const ends = ser ? [ser.caseIdFor(1), ser.caseIdFor(ser.total)] : [];
  const [first, last] = useQueries({
    queries: ends.map((id) => ({
      queryKey: ["case", id],
      queryFn: () => api<PatientCase>(`/api/cases/${encodeURIComponent(id)}`),
      staleTime: Infinity,
    })),
  });
  const a = a1c(first?.data), b = a1c(last?.data);
  if (a == null || b == null) return null;
  const d = b - a;
  if (Math.abs(d) <= 0.05)
    return <span className="ml-2 text-xs text-slate-400" title={`HbA1c stable (${a}% → ${b}%)`}>■</span>;
  return (
    <span
      className={`ml-2 rounded-full px-1.5 py-0.5 text-[11px] font-semibold tabular-nums ${d > 0 ? "bg-red-50 text-red-700" : "bg-green-50 text-green-800"}`}
      title={`HbA1c ${a}% → ${b}% across ${ser!.total} visits`}
    >
      {d > 0 ? "▲" : "▼"} {Math.abs(d).toFixed(1)}
    </span>
  );
}
