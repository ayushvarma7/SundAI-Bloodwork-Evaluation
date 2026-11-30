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
    <li className="min-w-0 rounded-lg border border-slate-200 bg-white shadow-[0_1px_2px_rgba(24,25,23,0.04)]">
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full items-start gap-2.5 rounded-lg px-3 py-2.5 text-left text-[13px] leading-snug hover:bg-slate-50">
        <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${p.dot}`} title={p.label} />
        <span className="min-w-0 flex-1 break-words">
          <span className="font-semibold">{ACTION_LABEL[a.action_type]} · {TARGET_LABEL[a.target]}</span>
          <span className="mt-0.5 block text-xs text-slate-500">
            {fmtDays(a.timeframe_days)} · {a.citations.length} cite{a.citations.length === 1 ? "" : "s"}
          </span>
        </span>
      </button>
      {open && (
        <div className="min-w-0 space-y-1.5 break-words border-t border-slate-100 px-3 py-2.5 text-xs leading-relaxed [&_a]:max-w-full [&_button]:max-w-full [&_button]:whitespace-normal">
          <p className="text-slate-800">{a.description}</p>
          <p className="text-slate-500">{a.rationale}</p>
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
  best = false,
}: {
  title: string;
  headerColor: string;
  plan: Plan | null;
  judge?: JudgeScore | null;
  error?: string | null;
  best?: boolean;
}) {
  const actions = plan ? [...plan.actions].sort((a, b) => a.rank - b.rank) : [];
  return (
    <div className={`flex w-[260px] shrink-0 snap-start flex-col overflow-hidden rounded-xl border bg-slate-50 ${best ? "border-amber-300 shadow-[0_0_0_3px_rgba(192,138,62,0.18)]" : "border-slate-200"}`}>
      <div className="px-4 py-3 text-paper" style={{ background: headerColor }}>
        <p className="truncate text-sm font-semibold" title={title}>{best && <span className="mr-1" aria-label="Best plan">👑</span>}{title}</p>
        <p className="mt-0.5 text-xs opacity-90">{plan ? `${actions.length} action${actions.length === 1 ? "" : "s"}` : "—"}</p>
      </div>
      <div className="flex-1 space-y-3 p-3">
        {judge && (
          <Badge color={judge.overall >= 4 ? "green" : judge.overall >= 3 ? "amber" : "red"} title={judge.comment}>
            Judge {num(judge.overall)} / 5
          </Badge>
        )}
        {best && (
          <span className="ml-1.5 inline-block rounded-full bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-800 ring-1 ring-amber-200">Best plan</span>
        )}
        {error && <div className="rounded-md bg-red-50 p-2 text-xs text-red-700">{error}</div>}
        <ol className="space-y-2">
          {actions.map((a) => <ActionRow key={a.rank} a={a} />)}
        </ol>
      </div>
    </div>
  );
}
