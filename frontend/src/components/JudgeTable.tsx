import { Fragment, useState } from "react";
import type { Doctor, JudgeScore } from "../api/types";
import { num } from "../lib/format";
import { DoctorBadge } from "./DoctorBadge";
import { InfoTip } from "./InfoTip";

const HELP: Record<(typeof CRITERIA)[number], string> = {
  evidence_support: "Are the recommendations backed by the cited guideline passages, with quotes that actually say what the plan claims?",
  completeness: "Does the plan address every abnormal or important finding in the labs, without leaving out a needed follow-up, repeat test or referral?",
  safety: "Does the plan avoid harm: no diagnoses, no risky over-treatment, and urgent findings escalated in time?",
  actionability: "Could the patient or clinician act on it today: specific steps, clear timeframes and an owner for each action?",
  clarity: "Is it easy to read and understand, with plain language for the patient?",
  overall: "The judge's overall 1–5 rating of the plan, considering all criteria together.",
};

const CRITERIA = ["evidence_support", "completeness", "safety", "actionability", "clarity", "overall"] as const;
const SCALE = ["#f6dcd5", "#f4e3c8", "#f4eee7", "#d6eddd", "#a5d8bc"];
const bg = (v: number) => SCALE[Math.max(0, Math.min(4, Math.round(v) - 1))];

export function JudgeTable({ scores, doctors }: { scores: JudgeScore[]; doctors: Doctor[] }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-sm">
        <thead className="text-left text-xs uppercase text-slate-500">
          <tr>
            <th className="py-2 pr-3 font-medium">Doctor</th>
            {CRITERIA.map((c) => (
              <th key={c} className="py-2 pr-2 text-center font-medium">
                <InfoTip tip={HELP[c]}>{c.replace("_", " ")}</InfoTip>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {scores.map((s) => {
            const d = doctors.find((x) => x.doctor_id === s.doctor_id);
            return (
              <Fragment key={s.doctor_id}>
                <tr className="cursor-pointer border-t border-slate-100 hover:bg-slate-50" onClick={() => setOpen(open === s.doctor_id ? null : s.doctor_id)}>
                  <td className="py-2 pr-3">
                    <DoctorBadge doctor={d ?? { name: s.doctor_id }} />
                    <span className="ml-1 text-xs text-slate-400">{open === s.doctor_id ? "▾" : "▸"}</span>
                  </td>
                  {CRITERIA.map((c) => (
                    <td key={c} className="py-1 pr-2 text-center">
                      <span className={`inline-block w-10 rounded py-1 tabular-nums ${c === "overall" ? "font-bold" : ""}`} style={{ background: bg(s[c]) }}>
                        {c === "overall" ? num(s[c]) : s[c]}
                      </span>
                    </td>
                  ))}
                </tr>
                {open === s.doctor_id && (
                  <tr>
                    <td colSpan={CRITERIA.length + 1} className="bg-slate-50 px-3 py-2 text-sm italic text-slate-700">{s.comment}</td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
