import type { Plan } from "../api/types";
import { ACTION_LABEL, DISCLAIMER, TARGET_LABEL } from "../lib/constants";
import { fmtDate } from "../lib/format";
import { Card } from "./Card";

export type Support = { n: number; total: number };

export function PatientView({ plan, support }: { plan: Plan; support?: (a: Plan["actions"][number]) => Support | null }) {
  const steps = [...plan.actions].sort((a, b) => {
    if (!a.due_date) return 1;
    if (!b.due_date) return -1;
    return a.due_date.localeCompare(b.due_date);
  });
  return (
    <div className="space-y-4">
      <Card>
        <p className="text-lg leading-relaxed text-slate-800">{plan.patient_message}</p>
      </Card>
      <Card title="Your next steps">
        <ol className="relative ml-2 border-l-2 border-slate-200">
          {steps.map((a) => (
            <li key={a.rank} className="mb-5 ml-5 last:mb-0">
              <span className="absolute -left-[7px] mt-1.5 h-3 w-3 rounded-full bg-blue-600" />
              <p className="text-sm font-semibold text-blue-700">{a.due_date ? fmtDate(a.due_date) : "Ongoing"}</p>
              <p className="text-base text-slate-800">{a.description}</p>
              {support?.(a) && <AgreeChip s={support(a)!} />}
            </li>
          ))}
        </ol>
      </Card>
      <Card title="Questions to ask your doctor">
        <ul className="list-disc space-y-1.5 pl-5 text-base text-slate-800">
          {plan.actions.map((a) => (
            <li key={a.rank}>{`Should I ${ACTION_LABEL[a.action_type].toLowerCase()} for ${TARGET_LABEL[a.target]}, and when?`}</li>
          ))}
        </ul>
      </Card>
      <p className="text-center font-bold text-slate-800">{DISCLAIMER}</p>
    </div>
  );
}

function AgreeChip({ s }: { s: Support }) {
  const all = s.n === s.total;
  return (
    <span
      className={`mt-1 inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${all ? "bg-green-50 text-green-800" : "bg-amber-50 text-amber-800"}`}
    >
      <span className="flex gap-0.5" aria-hidden>
        {Array.from({ length: s.total }, (_, i) => (
          <span key={i} className={`h-1.5 w-1.5 rounded-full ${i < s.n ? (all ? "bg-green-600" : "bg-amber-500") : "bg-slate-300"}`} />
        ))}
      </span>
      {all ? `All ${s.total} reviewers agree` : `${s.n} of ${s.total} reviewers recommend this`}
    </span>
  );
}
