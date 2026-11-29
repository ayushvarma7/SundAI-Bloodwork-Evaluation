import clsx from "clsx";
import type { Disagreement, Doctor } from "../api/types";
import { actionKeyLabel } from "../lib/constants";
import { fmtDays } from "../lib/format";

export function DisagreementTable({ rows, doctors }: { rows: Disagreement[]; doctors: Doctor[] }) {
  if (!rows.length) return <p className="text-sm text-slate-500">All doctors agreed on every action.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-sm">
        <thead className="text-left text-xs uppercase text-slate-500">
          <tr>
            <th className="py-2 pr-3 font-medium">Action</th>
            {doctors.map((d) => (
              <th key={d.doctor_id} className="py-2 pr-3 text-center font-medium" style={{ color: d.color }}>
                {d.name.split(" ")[0]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const tf = Object.values(r.timeframes).filter((x): x is number => x != null);
            const spread = tf.length >= 2 && Math.max(...tf) - Math.min(...tf) > 30;
            return (
              <tr key={r.action_key} className={clsx("border-t border-slate-100", spread && "bg-amber-50")}>
                <td className="py-2 pr-3 font-medium">
                  {actionKeyLabel(r.action_key)}
                  {spread && <span className="ml-2 text-xs font-normal text-amber-700">timing differs</span>}
                </td>
                {doctors.map((d) => (
                  <td key={d.doctor_id} className="py-2 pr-3 text-center text-xs">
                    {r.included_by.includes(d.doctor_id) ? (
                      <span className="text-green-700">✓ {fmtDays(r.timeframes[d.doctor_id])}</span>
                    ) : (
                      <span className="text-slate-400">—</span>
                    )}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
