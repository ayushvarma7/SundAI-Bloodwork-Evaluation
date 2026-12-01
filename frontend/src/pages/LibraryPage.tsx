import { useState } from "react";
import { pdfUrl } from "../api/client";
import { useDocuments, useHealth, useSearch } from "../api/hooks";
import { Badge } from "../components/Badge";
import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import { ErrorBox } from "../components/ErrorBox";
import { EvidenceProvider, useEvidenceDrawer } from "../components/EvidenceDrawer";
import { PdfUpload } from "../components/PdfUpload";
import { Pager, usePager } from "../components/Pager";
import { RowsSkeleton } from "../components/Skeleton";
import { Spinner } from "../components/Spinner";

function SearchCard() {
  const [q, setQ] = useState("");
  const [k, setK] = useState(8);
  const search = useSearch();
  const { open } = useEvidenceDrawer();
  return (
    <Card title="Test retrieval">
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (q.trim()) search.mutate({ query: q, k });
        }}
      >
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="e.g. HbA1c 6.5% confirm repeat test"
          aria-label="Search query"
          className="min-w-0 flex-1 rounded-lg border border-slate-300 px-2 py-1.5 text-sm"
        />
        <select value={k} onChange={(e) => setK(Number(e.target.value))} aria-label="Results" className="rounded-lg border border-slate-300 px-2 text-sm">
          {[5, 8, 12].map((n) => <option key={n} value={n}>k={n}</option>)}
        </select>
        <button className="rounded-lg bg-ink px-3 py-1.5 text-sm font-medium text-paper hover:bg-slate-700">Search</button>
      </form>
      {search.isPending && <Spinner />}
      {search.isError && <div className="mt-3"><ErrorBox error={search.error} /></div>}
      {search.data && (
        <ul className="mt-3 space-y-3">
          {search.data.length === 0 && <li className="text-sm text-slate-500">No hits.</li>}
          {search.data.map((h) => (
            <li key={h.chunk.chunk_id} className="rounded-lg border border-slate-200 p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge color="blue">{h.score.toFixed(2)}</Badge>
                <span className="font-medium">{h.chunk.doc_title}</span>
                <span className="text-slate-500">p.{h.chunk.page_start}</span>
              </div>
              <p className="mt-1 text-slate-700">
                {h.chunk.text.slice(0, 400)}
                {h.chunk.text.length > 400 && "…"}{" "}
                <button onClick={() => open({ chunkId: h.chunk.chunk_id })} className="font-medium text-blue-600 hover:underline">
                  Open
                </button>
              </p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function LibraryPage() {
  const docs = useDocuments();
  const docPg = usePager(docs.data ?? []);
  const health = useHealth();
  return (
    <EvidenceProvider>
      <div className="space-y-6">
        <h1 className="font-serif text-4xl">Evidence Library</h1>
        <div className="grid gap-6 lg:grid-cols-3">
          <PdfUpload />
          <div className="min-w-0 lg:col-span-2">
            <SearchCard />
          </div>
        </div>
        <Card title={`Documents${docs.data ? ` (${docs.data.length})` : ""}`} className="overflow-x-auto">
          {docs.isLoading && <RowsSkeleton />}
          {docs.isError && <ErrorBox error={docs.error} onRetry={() => docs.refetch()} />}
          {docs.data?.length === 0 && (
            <EmptyState title={health.data && !health.data.index_ready ? "Building the library from open-access papers…" : "No documents yet"} />
          )}
          {!!docs.data?.length && (
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase text-slate-500">
                <tr>
                  <th className="py-2 pr-3 font-medium">Title</th>
                  <th className="py-2 pr-3 font-medium">Year</th>
                  <th className="py-2 pr-3 font-medium">Citation (as recorded by PMC)</th>
                  <th className="py-2 pr-3 text-right font-medium">Pages</th>
                  <th className="py-2 pr-3 text-right font-medium">Chunks</th>
                  <th className="py-2 font-medium">Source</th>
                </tr>
              </thead>
              <tbody>
                {docPg.rows.map((d) => (
                  <tr key={d.doc_id} className="border-t border-slate-100 align-top">
                    <td className="py-2 pr-3">
                      <a href={d.source_url ?? pdfUrl(d.doc_id)} target="_blank" rel="noreferrer" className="text-blue-700 hover:underline">{d.title}</a>
                      {d.source_url && (
                        <a href={pdfUrl(d.doc_id)} target="_blank" rel="noreferrer" className="ml-2 text-xs text-slate-500 hover:underline">
                          {d.format === "pmc_full_text" ? "stored text" : "PDF"}
                        </a>
                      )}
                    </td>
                    <td className="py-2 pr-3">{d.year ?? "—"}</td>
                    <td className="py-2 pr-3 text-slate-600">{d.citation ?? d.journal ?? "—"}</td>
                    <td className="py-2 pr-3 text-right tabular-nums">{d.format === "pmc_full_text" ? "—" : d.pages}</td>
                    <td className="py-2 pr-3 text-right tabular-nums">{d.n_chunks}</td>
                    <td className="py-2">
                      {d.format === "original_pdf" && <Badge color="blue">PMC · original PDF</Badge>}
                      {d.format === "pmc_full_text" && <Badge color="slate">PMC · full text</Badge>}
                      {d.format === "upload" && <Badge color="violet">Uploaded</Badge>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {!!docs.data?.length && <Pager pager={docPg} label="documents" />}
        </Card>
      </div>
    </EvidenceProvider>
  );
}
