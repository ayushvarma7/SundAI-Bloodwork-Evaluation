import type { Doctor } from "../api/types";

export function AgreementHeatmap({ matrix, doctors }: { matrix: Record<string, Record<string, number>>; doctors: Doctor[] }) {
  const ids = Object.keys(matrix);
  const short = (id: string) => doctors.find((d) => d.doctor_id === id)?.name.split(" ")[0] ?? id;
  return (
    <div className="overflow-x-auto">
      <div className="inline-grid gap-1 text-xs" style={{ gridTemplateColumns: `auto repeat(${ids.length}, minmax(52px, 1fr))` }}>
        <div />
        {ids.map((c) => (
          <div key={c} className="px-1 pb-1 text-center font-medium text-slate-600">{short(c)}</div>
        ))}
        {ids.map((r) => (
          <div key={r} className="contents">
            <div className="flex items-center pr-2 font-medium text-slate-600">{short(r)}</div>
            {ids.map((c) => {
              const v = matrix[r]?.[c] ?? 0;
              return (
                <div
                  key={c}
                  title={`${short(r)} × ${short(c)}: ${v.toFixed(2)}`}
                  className="flex h-12 items-center justify-center rounded tabular-nums font-semibold"
                  style={{ background: `rgba(52, 106, 80, ${v})`, color: v > 0.5 ? "#fffaf7" : "#181917" }}
                >
                  {v.toFixed(2)}
                </div>
              );
            })}
          </div>
        ))}
      </div>
      <p className="mt-2 text-xs text-slate-500">Average overlap of recommended actions (Jaccard). 1.0 = identical plans.</p>
    </div>
  );
}

export function kappaLabel(k: number) {
  if (k < 0) return "worse than chance";
  if (k < 0.2) return "slight";
  if (k < 0.4) return "fair";
  if (k < 0.6) return "moderate";
  if (k < 0.8) return "substantial";
  return "almost perfect";
}
