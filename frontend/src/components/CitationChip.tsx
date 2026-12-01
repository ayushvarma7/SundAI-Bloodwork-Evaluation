import clsx from "clsx";
import type { Citation } from "../api/types";
import { hasRealPages, useDocLookup } from "../lib/provenance";
import { useEvidenceDrawer } from "./EvidenceDrawer";

const trunc = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

export function CitationChip({ c }: { c: Citation }) {
  const { open } = useEvidenceDrawer();
  const doc = useDocLookup()[c.doc_id ?? ""];
  const where = hasRealPages(doc) ? `p.${c.page ?? "?"}` : "PMC full text";
  const label = `${where} · ${trunc(c.doc_title ?? c.chunk_id, 28)}`;
  return (
    <button
      onClick={() => open({ chunkId: c.chunk_id, quote: c.quote })}
      title={`${c.quote}${doc?.citation ? `\n\n${doc.citation}` : ""}`}
      className={clsx(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset hover:brightness-95",
        c.valid === true && "bg-green-50 text-green-800 ring-green-200",
        c.valid === false && "bg-red-50 text-red-700 ring-red-200",
        c.valid == null && "bg-slate-100 text-slate-700 ring-slate-200",
      )}
    >
      {c.valid === false && <span aria-label="invalid citation">⚠</span>}
      {label}
    </button>
  );
}

export function CitationRow({ citations }: { citations: Citation[] }) {
  if (!citations.length) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-1.5">
      {citations.map((c, i) => (
        <CitationChip key={c.chunk_id + i} c={c} />
      ))}
    </div>
  );
}
