import type { Finding } from "../api/types";
import { STATUS_STYLE, labLabel } from "../lib/constants";
import { Badge } from "./Badge";
import { CitationRow } from "./CitationChip";

export function FindingList({ findings }: { findings: Finding[] }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {findings.map((f, i) => {
        const s = STATUS_STYLE[f.status];
        return (
          <div key={f.biomarker + i} className="rounded-lg border border-slate-200 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold">{labLabel(f.biomarker)}</span>
              <span className="flex items-center gap-2 text-sm">
                {f.value != null && (
                  <span className="tabular-nums">
                    {f.value} {f.unit}
                  </span>
                )}
                <Badge color={s.color} className={s.bold ? "font-bold" : undefined}>
                  {s.label}
                </Badge>
              </span>
            </div>
            <p className="mt-1 text-sm text-slate-600">{f.interpretation}</p>
            <CitationRow citations={f.citations} />
          </div>
        );
      })}
    </div>
  );
}
