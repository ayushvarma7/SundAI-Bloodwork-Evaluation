import type { Action } from "../api/types";
import { ACTION_LABEL, PRIORITY_STYLE, TARGET_LABEL } from "../lib/constants";
import { fmtDate, fmtDays } from "../lib/format";
import { Badge } from "./Badge";
import { CitationRow } from "./CitationChip";

export function ActionList({ actions }: { actions: Action[] }) {
  const sorted = [...actions].sort((a, b) => a.rank - b.rank);
  return (
    <ol className="space-y-3">
      {sorted.map((a) => {
        const p = PRIORITY_STYLE[a.priority];
        return (
          <li key={a.rank} className="flex gap-4 rounded-xl border border-line bg-paper/60 p-4 transition-colors hover:border-slate-300 hover:bg-white">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-mint-pale font-serif text-base text-mint-ink ring-1 ring-green-200">
              {a.rank}
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <Badge color={p.color}>{p.label}</Badge>
                <span className="font-semibold">
                  {ACTION_LABEL[a.action_type]} · {TARGET_LABEL[a.target]}
                  {a.target_detail && <span className="font-normal text-slate-500"> ({a.target_detail})</span>}
                </span>
              </div>
              <p className="mt-1 text-sm text-slate-800">{a.description}</p>
              <p className="mt-1 text-sm font-medium text-slate-700">
                {a.due_date ? `Due ${fmtDate(a.due_date)} (${fmtDays(a.timeframe_days)})` : "Ongoing"}
              </p>
              <p className="mt-1 text-sm text-slate-500">{a.rationale}</p>
              <CitationRow citations={a.citations} />
            </div>
          </li>
        );
      })}
    </ol>
  );
}
