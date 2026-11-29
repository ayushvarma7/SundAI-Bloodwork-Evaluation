import { useState } from "react";
import type { Action, JudgeScore, Plan } from "../api/types";
import { ACTION_LABEL, PRIORITY_STYLE, TARGET_LABEL } from "../lib/constants";
import { fmtDays, num } from "../lib/format";
import { Badge } from "./Badge";
import { CitationRow } from "./CitationChip";

function ActionRow({ a }: { a: Action }) {
  const [open, setOpen] = useState(false);
  const p = PRIORITY_STYLE[a.priority];
  return (
    <li className="rounded-md border border-slate-200 bg-white">
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full items-start gap-2 p-2 text-left text-xs hover:bg-slate-50">
        <span className={`mt-1 h-2 w-2 shrink-0 rounded-full ${p.dot}`} title={p.label} />
        <span className="flex-1">
          <span className="font-semibold">{ACTION_LABEL[a.action_type]} · {TARGET_LABEL[a.target]}</span>
          <span className="block text-slate-500">
            {fmtDays(a.timeframe_days)} · {a.citations.length} cite{a.citations.length === 1 ? "" : "s"}
          </span>
        </span>
      </button>
      {open && (
        <div className="border-t border-slate-100 p-2 text-xs">
          <p className="text-slate-800">{a.description}</p>
          <p className="mt-1 text-slate-500">{a.rationale}</p>
          <CitationRow citations={a.citations} />
        </div>
      )}
    </li>
  );
}

export function PlanColumn({
  title,
  headerColor,
  plan,
  judge,
  error,
}: {
  title: string;
  headerColor: string;
  plan: Plan | null;
  judge?: JudgeScore | null;
  error?: string | null;
}) {
  const actions = plan ? [...plan.actions].sort((a, b) => a.rank - b.rank) : [];
  return (
    <div className="flex min-w-[220px] flex-col overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
      <div className="px-3 py-2 text-paper" style={{ background: headerColor }}>
        <p className="truncate text-sm font-semibold" title={title}>{title}</p>
        <p className="text-xs opacity-90">{plan ? `${actions.length} action${actions.length === 1 ? "" : "s"}` : "—"}</p>
      </div>
      <div className="flex-1 space-y-2 p-2">
        {judge && (
          <Badge color={judge.overall >= 4 ? "green" : judge.overall >= 3 ? "amber" : "red"} title={judge.comment}>
            Judge {num(judge.overall)} / 5
          </Badge>
        )}
        {error && <div className="rounded-md bg-red-50 p-2 text-xs text-red-700">{error}</div>}
        <ol className="space-y-1.5">
          {actions.map((a) => <ActionRow key={a.rank} a={a} />)}
        </ol>
      </div>
    </div>
  );
}
