import { useQueries } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { useEvaluations } from "../api/hooks";
import type { EvaluationRun } from "../api/types";
import { useBookmarks } from "../lib/bookmarks";
import { fmtDate } from "../lib/format";
import { BookmarkStar } from "./BookmarkStar";
import { Pager, usePager } from "./Pager";
import { EmptyState } from "./EmptyState";
import { RowsSkeleton } from "./Skeleton";

const STATUS: Record<string, string> = { done: "Ready", running: "Being reviewed…", queued: "Waiting…", error: "Couldn't finish" };

/** Patient view of the Doctor Panel: just their care plans, no doctors, styles or settings. */
export function PatientPlansList() {
  const runs = useEvaluations();
  const marks = useBookmarks();
  const list = [...(runs.data ?? [])].sort((a, b) => Number(marks.includes(b.run_id)) - Number(marks.includes(a.run_id)));
  const pg = usePager(list, 10);
  const details = useQueries({
    queries: pg.rows.map((r) => ({
      queryKey: ["evaluation", r.run_id],
      queryFn: () => api<EvaluationRun>(`/api/evaluations/${encodeURIComponent(r.run_id)}`),
      staleTime: 60_000,
    })),
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-serif text-4xl">My care plans</h1>
        <p className="mt-2 max-w-2xl text-slate-600">
          Each plan comes from several independent reviewers who read your lab results and published guidelines, then agreed on next steps.
          Take it to your doctor; it is not a diagnosis.
        </p>
      </div>
      {runs.isLoading && <RowsSkeleton rows={4} />}
      {runs.data?.length === 0 && <EmptyState title="No care plans yet" text="Open one of your lab results and ask for a review." />}
      <ul className="grid gap-3 md:grid-cols-2">
        {pg.rows.map((r, i) => {
          const d = details[i]?.data;
          const label = d?.cases[0]?.case_label ?? "Lab review";
          const steps = d?.cases[0]?.consensus?.actions.length ?? d?.cases[0]?.reference?.plan.actions.length;
          return (
            <li key={r.run_id}>
              <Link
                to={`/evaluate/${r.run_id}`}
                className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-4 transition-colors hover:border-green-300 hover:bg-green-50/40"
              >
                <BookmarkStar id={r.run_id} size="sm" />
                <span className="min-w-0 flex-1">
                  <span className="block font-medium text-slate-900">{label}</span>
                  <span className="mt-0.5 block text-sm text-slate-500">
                    {fmtDate(r.created_at)} · {STATUS[r.status] ?? r.status}
                    {steps != null && r.status === "done" && ` · ${steps} next step${steps === 1 ? "" : "s"}`}
                  </span>
                </span>
                <span className="text-green-700">→</span>
              </Link>
            </li>
          );
        })}
      </ul>
      <Pager pager={pg} label="care plans" />
    </div>
  );
}
