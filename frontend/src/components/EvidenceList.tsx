import type { Chunk } from "../api/types";
import { useEvidenceDrawer } from "./EvidenceDrawer";
import { EmptyState } from "./EmptyState";

/** analysis.evidence grouped by doc_title. Used on Case Detail and Run Detail. */
export function EvidenceList({ evidence }: { evidence: Chunk[] }) {
  const { open } = useEvidenceDrawer();
  if (!evidence.length) return <EmptyState title="No evidence retrieved" />;
  const groups = new Map<string, Chunk[]>();
  for (const c of evidence) groups.set(c.doc_title, [...(groups.get(c.doc_title) ?? []), c]);
  return (
    <div className="space-y-4">
      {[...groups].map(([title, chunks]) => (
        <div key={title} className="rounded-lg border border-slate-200 p-3">
          <h4 className="font-semibold text-slate-900">{title}</h4>
          <ul className="mt-2 space-y-2">
            {chunks.map((c) => (
              <li key={c.chunk_id} className="text-sm">
                <span className="mr-2 font-medium text-slate-500">p.{c.page_start}</span>
                <span className="text-slate-700">
                  {c.text.slice(0, 300)}
                  {c.text.length > 300 && "…"}
                </span>{" "}
                <button onClick={() => open({ chunkId: c.chunk_id })} className="font-medium text-blue-600 hover:underline">
                  Open
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
