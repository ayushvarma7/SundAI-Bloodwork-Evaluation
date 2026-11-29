import clsx from "clsx";
import type { Finding, Lab } from "../api/types";
import { STATUS_STYLE, labLabel } from "../lib/constants";

export function LabTable({ labs, findings }: { labs: Lab[]; findings?: Finding[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-xs uppercase text-slate-500">
          <tr>
            <th className="py-1.5 pr-2 font-medium">Lab</th>
            <th className="py-1.5 pr-2 text-right font-medium">Value</th>
            <th className="py-1.5 font-medium">Unit</th>
          </tr>
        </thead>
        <tbody>
          {labs.map((l) => {
            const f = findings?.find((x) => x.biomarker === l.name);
            const s = f ? STATUS_STYLE[f.status] : null;
            return (
              <tr key={l.name + l.raw_name} className={clsx("border-t border-slate-100", s?.row)}>
                <td className="py-1.5 pr-2">
                  <span className="font-medium">{labLabel(l.name)}</span>
                  {l.raw_name !== l.name && <span className="block text-xs text-slate-400">{l.raw_name}</span>}
                </td>
                <td className="py-1.5 pr-2 text-right tabular-nums">
                  {l.value}
                  {s && f!.status !== "normal" && f!.status !== "unknown" && (
                    <span className="ml-1 text-xs text-slate-500">({s.label.toLowerCase()})</span>
                  )}
                </td>
                <td className="py-1.5 text-slate-500">{l.unit ?? ""}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
