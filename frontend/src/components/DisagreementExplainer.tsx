import type { CaseResult, Citation, Doctor } from "../api/types";
import { actionKeyLabel } from "../lib/constants";
import { fmtDays } from "../lib/format";
import { useEvidenceDrawer } from "./EvidenceDrawer";

type Stance = { d: Doctor; days: number | null; cite: Citation | null };

const short = (s: string, n = 140) => (s.length > n ? `${s.slice(0, n).trimEnd()}…` : s);

/**
 * Explains each disagreement in plain words: who acts sooner, who waits or skips it,
 * each doctor's style, and the evidence each side cited. Built from the plans; no extra model call.
 */
export function DisagreementExplainer({ c, doctors }: { c: CaseResult; doctors: Doctor[] }) {
  const { open } = useEvidenceDrawer();
  const stanceOf = (d: Doctor, key: string): Stance | null => {
    const plan = c.doctor_plans.find((p) => p.doctor_id === d.doctor_id)?.plan;
    const a = plan?.actions.find((x) => `${x.action_type}:${x.target}` === key);
    return a ? { d, days: a.timeframe_days, cite: a.citations[0] ?? null } : null;
  };

  const items = c.disagreements
    .map((r) => {
      const inc = doctors.map((d) => stanceOf(d, r.action_key)).filter((x): x is Stance => !!x);
      const exc = doctors.filter((d) => r.excluded_by.includes(d.doctor_id));
      const tf = inc.map((s) => s.days).filter((x): x is number => x != null);
      const spread = tf.length >= 2 ? Math.max(...tf) - Math.min(...tf) : 0;
      return { r, inc: [...inc].sort((a, b) => (a.days ?? 1e9) - (b.days ?? 1e9)), exc, spread };
    })
    .filter((x) => x.exc.length > 0 || x.spread > 30)
    .sort((a, b) => b.exc.length - a.exc.length || b.spread - a.spread)
    .slice(0, 4);

  if (!items.length) return null;

  return (
    <div className="mt-5 space-y-3">
      <h3 className="font-serif text-xl text-slate-900">Why they disagree</h3>
      {items.map(({ r, inc, exc, spread }) => {
        const first = inc[0];
        const last = inc[inc.length - 1];
        return (
          <div key={r.action_key} className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="font-semibold text-slate-900">{actionKeyLabel(r.action_key)}</p>
            <p className="mt-1 text-sm leading-relaxed text-slate-700">
              {exc.length > 0 ? (
                <>
                  <b>{inc.length}</b> of {inc.length + exc.length} doctors recommend this; {exc.map((d) => d.name).join(", ")}{" "}
                  {exc.length === 1 ? "leaves" : "leave"} it out.{" "}
                  {exc[0].description && <>That matches its style (<i>{exc[0].style.toLowerCase()}</i>): {short(exc[0].description, 110)}</>}
                </>
              ) : (
                <>
                  All doctors include it, but timing varies by {fmtDays(spread).replace("in ", "")}: {first.d.name} acts{" "}
                  <b>{fmtDays(first.days)}</b> while {last.d.name} waits until <b>{fmtDays(last.days).replace("in ", "")}</b>.{" "}
                  {last.d.style && <>The later timing matches its style (<i>{last.d.style.toLowerCase()}</i>).</>}
                </>
              )}
            </p>
            <ul className="mt-3 grid gap-2 sm:grid-cols-2">
              {inc.slice(0, 4).map((s) => (
                <li key={s.d.doctor_id} className="rounded-lg border-l-4 bg-slate-50 px-3 py-2 text-xs" style={{ borderLeftColor: s.d.color }}>
                  <p className="font-semibold text-slate-800">
                    {s.d.name} · {fmtDays(s.days)}
                  </p>
                  {s.cite ? (
                    <button type="button" onClick={() => open({ chunkId: s.cite!.chunk_id, quote: s.cite!.quote })} className="mt-1 text-left text-slate-600 hover:text-slate-900">
                      “{short(s.cite.quote)}” <span className="text-green-700 underline">{s.cite.doc_title ? short(s.cite.doc_title, 50) : "source"}</span>
                    </button>
                  ) : (
                    <p className="mt-1 italic text-slate-400">No citation given</p>
                  )}
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </div>
  );
}
