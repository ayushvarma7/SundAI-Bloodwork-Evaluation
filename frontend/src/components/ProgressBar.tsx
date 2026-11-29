export function ProgressBar({ done, total }: { done: number; total: number }) {
  const p = total ? Math.min(100, (done / total) * 100) : 0;
  return (
    <div className="flex items-center gap-3">
      <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-200" role="progressbar" aria-valuenow={done} aria-valuemax={total}>
        <div className="h-full rounded-full bg-blue-600 transition-all" style={{ width: `${p}%` }} />
      </div>
      <span className="text-sm tabular-nums text-slate-600">
        {done}/{total}
      </span>
    </div>
  );
}
