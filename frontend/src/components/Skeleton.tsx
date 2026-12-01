import clsx from "clsx";

export function Bone({ className }: { className?: string }) {
  return <div className={clsx("animate-pulse rounded-lg bg-slate-100", className)} />;
}

/** Page-shaped placeholder shown while data loads, so the layout doesn't jump. */
export function PageSkeleton({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" aria-label={label} className="space-y-6">
      <div className="space-y-2">
        <Bone className="h-4 w-28" />
        <Bone className="h-9 w-2/3" />
        <Bone className="h-3 w-56" />
      </div>
      <div className="grid gap-3 sm:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <Bone key={i} className="h-16" />)}
      </div>
      <Bone className="h-56" />
      <div className="grid gap-6 lg:grid-cols-3">
        <Bone className="h-64 lg:col-span-2" />
        <Bone className="h-64" />
      </div>
    </div>
  );
}

export function RowsSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="space-y-2 py-2">
      {Array.from({ length: rows }, (_, i) => <Bone key={i} className="h-9" />)}
    </div>
  );
}
