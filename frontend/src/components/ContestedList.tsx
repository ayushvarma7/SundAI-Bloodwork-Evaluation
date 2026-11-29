import type { EvaluationReport } from "../api/types";
import { actionKeyLabel } from "../lib/constants";
import { pct } from "../lib/format";

export function ContestedList({ items }: { items: EvaluationReport["most_contested_actions"] }) {
  if (!items.length) return <p className="text-sm text-slate-500">No contested actions.</p>;
  return (
    <ul className="space-y-2">
      {items.map((c) => (
        <li key={c.action_key} className="text-sm">
          <div className="flex justify-between gap-2">
            <span className="font-medium">{actionKeyLabel(c.action_key)}</span>
            <span className="whitespace-nowrap text-slate-500">
              {pct(c.mean_inclusion_rate)} · in {c.n_cases} case{c.n_cases === 1 ? "" : "s"}
            </span>
          </div>
          <div className="mt-1 h-2 rounded-full bg-slate-100">
            <div className="h-full rounded-full bg-amber-500" style={{ width: `${c.mean_inclusion_rate * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}
