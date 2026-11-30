import clsx from "clsx";
import { useState } from "react";
import { useClinicianReview, useDeleteClinicianReview, useSaveClinicianReview } from "../api/hooks";
import type { ActionType, CaseResult, ClinicianAction, ClinicianReview, ClinicianReviewIn, Doctor, Plan, Priority, Target } from "../api/types";
import { ACTION_LABEL, PRIORITY_STYLE, TARGET_LABEL, actionKeyLabel } from "../lib/constants";
import { fmtDate, fmtDays, pct } from "../lib/format";
import { ErrorBox } from "./ErrorBox";
import { InfoTip } from "./InfoTip";

export const CLINICIAN_COLOR = "#2f4858";
const TIMEFRAMES: [string, number | null][] = [
  ["Today / urgent", 0], ["1 week", 7], ["2 weeks", 14], ["1 month", 30], ["3 months", 90],
  ["6 months", 180], ["1 year", 365], ["2 years", 730], ["Ongoing", null],
];
const keyOf = (a: { action_type: string; target: string }) => `${a.action_type}:${a.target}`;

/** Turn the clinician's review into a Plan so it can sit beside the AI plans as a column. */
export function reviewToPlan(r: ClinicianReview): Plan {
  return {
    summary: r.notes,
    findings: [],
    patient_message: "",
    uncertainty_notes: "",
    actions: r.actions.map((a, i) => ({
      rank: i + 1,
      action_type: a.action_type,
      target: a.target,
      target_detail: null,
      description: a.note || `${ACTION_LABEL[a.action_type]} · ${TARGET_LABEL[a.target]}`,
      priority: a.priority,
      timeframe_days: a.timeframe_days,
      due_date: null,
      rationale: `Clinician's own recommendation (${r.reviewer}).`,
      citations: [],
    })),
  };
}

type Row = { id: string; name: string; color: string; plan: Plan };

function compare(review: ClinicianReview, rows: Row[]) {
  const mine = new Map(review.actions.map((a) => [keyOf(a), a.timeframe_days]));
  return rows.map((r) => {
    const theirs = new Map(r.plan.actions.map((a) => [keyOf(a), a.timeframe_days]));
    const shared = [...mine.keys()].filter((k) => theirs.has(k));
    const union = new Set([...mine.keys(), ...theirs.keys()]);
    const gaps = shared
      .map((k) => (mine.get(k) != null && theirs.get(k) != null ? Math.abs(mine.get(k)! - theirs.get(k)!) : null))
      .filter((x): x is number => x != null)
      .sort((a, b) => a - b);
    return {
      ...r,
      overlap: union.size ? shared.length / union.size : 1,
      caught: mine.size ? shared.length / mine.size : null,
      missed: [...mine.keys()].filter((k) => !theirs.has(k)),
      extra: [...theirs.keys()].filter((k) => !mine.has(k)),
      gap: gaps.length ? gaps[Math.floor(gaps.length / 2)] : null,
      score: review.ratings.find((x) => x.plan_id === r.id) ?? null,
    };
  });
}

function Stars({ value, onChange }: { value: number; onChange?: (v: number) => void }) {
  return (
    <span className="inline-flex" role={onChange ? "radiogroup" : undefined}>
      {[1, 2, 3, 4, 5].map((v) => (
        <button
          key={v}
          type="button"
          disabled={!onChange}
          onClick={() => onChange?.(v === value ? 0 : v)}
          aria-label={`${v} star${v > 1 ? "s" : ""}`}
          className={clsx("text-lg leading-none", v <= value ? "text-amber-500" : "text-slate-300", onChange && "hover:scale-110")}
        >
          ★
        </button>
      ))}
    </span>
  );
}

function ReviewForm({
  initial, rows, consensus, onCancel, onSave, saving,
}: {
  initial: ClinicianReviewIn;
  rows: Row[];
  consensus: Plan | null;
  onCancel?: () => void;
  onSave: (r: ClinicianReviewIn) => void;
  saving: boolean;
}) {
  const [reviewer, setReviewer] = useState(initial.reviewer);
  const [actions, setActions] = useState<ClinicianAction[]>(initial.actions ?? []);
  const [scores, setScores] = useState<Record<string, number>>(Object.fromEntries((initial.ratings ?? []).map((r) => [r.plan_id, r.score])));
  const [comments, setComments] = useState<Record<string, string>>(Object.fromEntries((initial.ratings ?? []).map((r) => [r.plan_id, r.comment])));
  const [notes, setNotes] = useState(initial.notes ?? "");
  const set = (i: number, patch: Partial<ClinicianAction>) => setActions(actions.map((a, j) => (j === i ? { ...a, ...patch } : a)));
  const select = "rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm";

  return (
    <form
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        onSave({
          reviewer: reviewer.trim(),
          actions,
          notes,
          ratings: Object.entries(scores).filter(([, s]) => s > 0).map(([plan_id, score]) => ({ plan_id, score, comment: comments[plan_id] ?? "" })),
        });
      }}
    >
      <label className="block max-w-sm text-sm font-medium text-slate-700">
        Your name
        <input required value={reviewer} onChange={(e) => setReviewer(e.target.value)} placeholder="Dr. Jane Smith, MD" className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 font-normal" />
      </label>

      <div>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm font-medium text-slate-700">1. Your plan: what would you do for this patient?</p>
          {consensus && actions.length === 0 && (
            <button
              type="button"
              className="text-xs text-green-700 underline"
              onClick={() => setActions(consensus.actions.map((a) => ({ action_type: a.action_type, target: a.target, timeframe_days: a.timeframe_days, priority: a.priority, note: "" })))}
            >
              Start from the AI consensus and edit
            </button>
          )}
        </div>
        <ul className="space-y-2">
          {actions.map((a, i) => (
            <li key={i} className="flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 p-2">
              <select aria-label="Action" className={select} value={a.action_type} onChange={(e) => set(i, { action_type: e.target.value as ActionType })}>
                {Object.entries(ACTION_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
              <select aria-label="Target" className={select} value={a.target} onChange={(e) => set(i, { target: e.target.value as Target })}>
                {Object.entries(TARGET_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
              <select
                aria-label="When"
                className={select}
                value={String(a.timeframe_days)}
                onChange={(e) => set(i, { timeframe_days: e.target.value === "null" ? null : Number(e.target.value) })}
              >
                {TIMEFRAMES.map(([l, d]) => <option key={l} value={String(d)}>{l}</option>)}
              </select>
              <select aria-label="Priority" className={select} value={a.priority} onChange={(e) => set(i, { priority: e.target.value as Priority })}>
                {Object.entries(PRIORITY_STYLE).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              </select>
              <input aria-label="Note" value={a.note} onChange={(e) => set(i, { note: e.target.value })} placeholder="Note (optional)" className="min-w-[140px] flex-1 rounded-md border border-slate-300 px-2 py-1.5 text-sm" />
              <button type="button" aria-label="Remove action" onClick={() => setActions(actions.filter((_, j) => j !== i))} className="px-2 text-slate-400 hover:text-red-600">✕</button>
            </li>
          ))}
        </ul>
        <button
          type="button"
          onClick={() => setActions([...actions, { action_type: "REPEAT_TEST", target: "hba1c", timeframe_days: 90, priority: "moderate", note: "" }])}
          className="mt-2 rounded-md border border-dashed border-slate-300 px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50"
        >
          + Add action
        </button>
      </div>

      <div>
        <p className="mb-2 text-sm font-medium text-slate-700">2. Rate each AI plan (1 = unsafe or unhelpful, 5 = what I'd do)</p>
        <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
          {rows.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-3 px-3 py-2">
              <span className="w-48 text-sm font-medium">
                <span className="mr-2 inline-block h-2.5 w-2.5 rounded-full" style={{ background: r.color }} />
                {r.name}
              </span>
              <Stars value={scores[r.id] ?? 0} onChange={(v) => setScores({ ...scores, [r.id]: v })} />
              <input
                aria-label={`Comment on ${r.name}`}
                value={comments[r.id] ?? ""}
                onChange={(e) => setComments({ ...comments, [r.id]: e.target.value })}
                placeholder="Why? (optional)"
                className="min-w-[160px] flex-1 rounded-md border border-slate-200 px-2 py-1 text-sm"
              />
            </li>
          ))}
        </ul>
      </div>

      <label className="block text-sm font-medium text-slate-700">
        3. Notes (optional)
        <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 font-normal" />
      </label>

      <div className="flex gap-2">
        <button type="submit" disabled={saving || !reviewer.trim()} className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-paper disabled:opacity-50">
          {saving ? "Saving…" : "Save review"}
        </button>
        {onCancel && <button type="button" onClick={onCancel} className="rounded-lg border border-slate-300 px-4 py-2 text-sm">Cancel</button>}
      </div>
    </form>
  );
}

/** A real clinician's plan and ratings for one case, compared against every AI plan. */
export function ClinicianReviewCard({ runId, c, doctors }: { runId: string; c: CaseResult; doctors: Doctor[] }) {
  const q = useClinicianReview(runId, c.case_id);
  const save = useSaveClinicianReview(runId, c.case_id);
  const del = useDeleteClinicianReview(runId, c.case_id);
  const [editing, setEditing] = useState(false);

  const rows: Row[] = [
    ...doctors.flatMap((d) => {
      const p = c.doctor_plans.find((x) => x.doctor_id === d.doctor_id)?.plan;
      return p ? [{ id: d.doctor_id, name: d.name, color: d.color, plan: p }] : [];
    }),
    ...(c.consensus ? [{ id: "consensus", name: "Consensus", color: "#181917", plan: c.consensus }] : []),
  ];
  const review = q.data ?? null;

  if (q.isLoading) return null;
  if (!review || editing) {
    return (
      <div>
        {!review && (
          <p className="mb-4 text-sm text-slate-600">
            Are you a clinician? Write the plan you would give this patient and rate each AI plan. Your plan becomes a column beside the AI
            doctors, and we measure how close each one comes to a real clinician.
          </p>
        )}
        <ReviewForm
          key={review?.updated_at ?? "new"}
          initial={review ?? { reviewer: "", actions: [], ratings: [], notes: "" }}
          rows={rows}
          consensus={c.consensus}
          onCancel={review ? () => setEditing(false) : undefined}
          saving={save.isPending}
          onSave={(body) => save.mutate(body, { onSuccess: () => setEditing(false) })}
        />
        {save.isError && <div className="mt-3"><ErrorBox error={save.error} /></div>}
      </div>
    );
  }

  const cmp = compare(review, rows);
  const closest = [...cmp].sort((a, b) => b.overlap - a.overlap)[0];
  const rated = cmp.filter((x) => x.score);
  const best = [...rated].sort((a, b) => b.score!.score - a.score!.score)[0];
  const meanScore = rated.length ? rated.reduce((s, x) => s + x.score!.score, 0) / rated.length : null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">
            Reviewed by <b className="text-slate-800">{review.reviewer}</b> · {fmtDate(review.updated_at)} · {review.actions.length} action
            {review.actions.length === 1 ? "" : "s"}
          </p>
          {review.notes && <p className="mt-1 max-w-3xl text-sm italic text-slate-700">“{review.notes}”</p>}
        </div>
        <div className="flex gap-2">
          <button type="button" onClick={() => setEditing(true)} className="rounded-full border border-slate-300 px-3 py-1 text-sm hover:bg-slate-50">Edit review</button>
          <button
            type="button"
            onClick={() => window.confirm("Delete this clinician review? This can't be undone.") && del.mutate()}
            className="rounded-full border border-slate-300 px-3 py-1 text-sm text-red-700 hover:bg-red-50"
          >
            Delete
          </button>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <div className="rounded-lg bg-slate-50 px-4 py-3">
          <p className="text-xs text-slate-500">Closest to the clinician</p>
          <p className="font-semibold" style={{ color: closest?.color }}>{closest?.name ?? "—"}</p>
          <p className="text-xs text-slate-500">{closest ? `${pct(closest.overlap)} action overlap` : ""}</p>
        </div>
        <div className="rounded-lg bg-slate-50 px-4 py-3">
          <p className="text-xs text-slate-500">Clinician's top-rated plan</p>
          <p className="font-semibold" style={{ color: best?.color }}>{best?.name ?? "Not rated"}</p>
          {best && <Stars value={best.score!.score} />}
        </div>
        <div className="rounded-lg bg-slate-50 px-4 py-3">
          <p className="text-xs text-slate-500">Average rating of AI plans</p>
          <p className="font-serif text-2xl">{meanScore == null ? "—" : `${meanScore.toFixed(1)} / 5`}</p>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] text-sm">
          <thead className="text-left text-xs uppercase text-slate-500">
            <tr>
              <th className="py-2 pr-3 font-medium">AI plan</th>
              <th className="py-2 pr-3 font-medium"><InfoTip tip="Share of all actions (from both plans) that both the AI and the clinician chose. 100% = identical plans." align="left">Overlap</InfoTip></th>
              <th className="py-2 pr-3 font-medium"><InfoTip tip="Share of the clinician's actions that this AI plan also included. Low = the AI missed things a clinician would do.">Caught</InfoTip></th>
              <th className="py-2 pr-3 font-medium"><InfoTip tip="Clinician actions this AI plan left out.">Missed</InfoTip></th>
              <th className="py-2 pr-3 font-medium"><InfoTip tip="Actions the AI added that the clinician didn't choose. Many extras can mean over-testing.">Extra</InfoTip></th>
              <th className="py-2 pr-3 font-medium"><InfoTip tip="Typical difference in timing between the AI and the clinician on the actions they share.">Timing gap</InfoTip></th>
              <th className="py-2 font-medium">Clinician rating</th>
            </tr>
          </thead>
          <tbody>
            {cmp.map((r) => (
              <tr key={r.id} className="border-t border-slate-100 align-top">
                <td className="whitespace-nowrap py-2 pr-3 font-medium">
                  <span className="mr-2 inline-block h-2.5 w-2.5 rounded-full" style={{ background: r.color }} />
                  {r.name}
                </td>
                <td className="py-2 pr-3">
                  <div className="flex items-center gap-2">
                    <div className="h-2 w-20 overflow-hidden rounded-full bg-slate-100">
                      <div className="h-full rounded-full" style={{ width: `${Math.round(r.overlap * 100)}%`, background: r.color }} />
                    </div>
                    <span className="tabular-nums">{pct(r.overlap)}</span>
                  </div>
                </td>
                <td className="py-2 pr-3 tabular-nums">{r.caught == null ? "—" : pct(r.caught)}</td>
                <td className="py-2 pr-3 text-xs text-red-700">{r.missed.map(actionKeyLabel).join(", ") || <span className="text-slate-400">none</span>}</td>
                <td className="py-2 pr-3 text-xs text-amber-800">{r.extra.map(actionKeyLabel).join(", ") || <span className="text-slate-400">none</span>}</td>
                <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{r.gap == null ? "—" : r.gap === 0 ? "same" : fmtDays(r.gap).replace("in ", "")}</td>
                <td className="py-2">
                  {r.score ? (
                    <>
                      <Stars value={r.score.score} />
                      {r.score.comment && <p className="text-xs italic text-slate-600">{r.score.comment}</p>}
                    </>
                  ) : (
                    <span className="text-slate-400">—</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
