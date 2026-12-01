import { Link } from "react-router-dom";
import { useCasePage, useEvaluations, useHealth } from "../api/hooks";
import { Card } from "../components/Card";
import { ErrorBox } from "../components/ErrorBox";

const STEPS = [
  ["Upload JSON", "Paste any lab JSON from the data team. Unknown fields are kept."],
  ["Retrieve evidence", "Search open-access papers for passages relevant to each result."],
  ["Plan with citations", "A ranked, dated follow-up plan where every step quotes its source."],
  ["Five doctors + judge", "Five clinical styles plan independently; a blinded judge scores them and a consensus is written."],
];

function Stat({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <Card>
      <p className="text-sm text-slate-500">{label}</p>
      <p className="mt-1 font-serif text-4xl tabular-nums">{value}</p>
      {sub && <p className="mt-1 text-xs text-slate-500">{sub}</p>}
    </Card>
  );
}

export default function HomePage() {
  const health = useHealth();
  const cases = useCasePage({ offset: 0, limit: 1 });
  const evals = useEvaluations();
  const h = health.data;
  return (
    <div className="space-y-6">
      <Card className="bg-gradient-to-br from-white via-paper to-mint-pale p-6 sm:p-8">
        <h1 className="max-w-3xl text-3xl leading-[1.15] sm:text-5xl">
          Turn a blood panel into a ranked, dated, evidence-cited follow-up plan, then see how five different doctor
          styles disagree.
        </h1>
        <div className="mt-5 flex flex-wrap gap-3">
          <Link to="/cases" className="rounded-lg bg-ink px-4 py-2 font-medium text-paper hover:bg-slate-700">
            Open cases
          </Link>
          <Link to="/evaluate" className="rounded-lg border border-slate-300 bg-white px-4 py-2 font-medium hover:bg-slate-50">
            Run doctor panel
          </Link>
        </div>
      </Card>

      {health.isError && <ErrorBox error={health.error} onRetry={() => health.refetch()} />}
      {h && !h.index_ready && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          The evidence library is being built from open-access papers. This takes a few minutes on first start.
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-3">
        <Stat label="Papers indexed" value={h?.corpus_documents ?? "…"} sub={h && `${h.corpus_chunks} chunks`} />
        <Stat label="Cases" value={cases.data?.counts.all.toLocaleString() ?? (cases.isError ? "—" : "…")} />
        <Stat label="Evaluation runs" value={evals.data?.length ?? (evals.isError ? "—" : "…")} />
      </div>

      <Card title="How it works">
        <ol className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {STEPS.map(([t, d], i) => (
            <li key={t} className="flex gap-3">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-blue-600 text-sm font-bold text-paper">
                {i + 1}
              </span>
              <div>
                <p className="font-semibold">{t}</p>
                <p className="text-sm text-slate-600">{d}</p>
              </div>
            </li>
          ))}
        </ol>
      </Card>
    </div>
  );
}
