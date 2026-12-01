import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useChunk } from "../api/hooks";
import { pdfUrl } from "../api/client";
import type { Chunk } from "../api/types";
import { findQuote } from "../lib/highlight";
import { FORMAT_LABEL, hasRealPages, useDocLookup } from "../lib/provenance";
import { Spinner } from "./Spinner";
import { ErrorBox } from "./ErrorBox";

type Target = { chunkId: string; quote?: string };
type Ctx = { open: (t: Target) => void };
const EvidenceCtx = createContext<Ctx>({ open: () => {} });

export const useEvidenceDrawer = () => useContext(EvidenceCtx);

/** Wrap a screen with this; any CitationChip / "Open" link below can open the drawer. */
export function EvidenceProvider({ evidence = [], children }: { evidence?: Chunk[]; children: ReactNode }) {
  const [target, setTarget] = useState<Target | null>(null);
  const open = useCallback((t: Target) => setTarget(t), []);
  const value = useMemo(() => ({ open }), [open]);
  return (
    <EvidenceCtx.Provider value={value}>
      {children}
      {target && <EvidenceDrawer target={target} evidence={evidence} onClose={() => setTarget(null)} />}
    </EvidenceCtx.Provider>
  );
}

function EvidenceDrawer({ target, evidence, onClose }: { target: Target; evidence: Chunk[]; onClose: () => void }) {
  const local = evidence.find((c) => c.chunk_id === target.chunkId) ?? null;
  const remote = useChunk(local ? null : target.chunkId);
  const chunk = local ?? remote.data ?? null;
  const doc = useDocLookup()[chunk?.doc_id ?? ""];
  const realPages = hasRealPages(doc);
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    panelRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "Tab" && panelRef.current) {
        const f = panelRef.current.querySelectorAll<HTMLElement>("button, a[href]");
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("keydown", onKey); prev?.focus(); };
  }, [onClose]);

  const span = chunk && target.quote ? findQuote(chunk.text, target.quote) : null;

  return (
    <div className="fixed inset-0 z-50">
      <div className="absolute inset-0 bg-slate-900/40" onClick={onClose} aria-hidden />
      <div
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label="Evidence"
        className="fixed inset-y-0 right-0 flex w-full max-w-xl flex-col overflow-y-auto bg-white shadow-2xl outline-none"
      >
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 p-4">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Evidence</p>
            <h3 className="mt-1 font-semibold text-slate-900">{chunk?.doc_title ?? target.chunkId}</h3>
            {doc && (
              <p className="mt-1 text-sm text-slate-700">
                {doc.citation ?? doc.journal}
                <span className="ml-2 inline-block rounded-full bg-blue-50 px-2 py-0.5 text-xs font-medium text-blue-800 ring-1 ring-inset ring-blue-200">
                  {FORMAT_LABEL[doc.format]}
                </span>
              </p>
            )}
            {chunk && (
              <p className="text-sm text-slate-500">
                {realPages ? (
                  <>
                    Page {chunk.page_start}
                    {chunk.page_end !== chunk.page_start && `–${chunk.page_end}`}
                  </>
                ) : (
                  "Passage from the PMC full text"
                )}{" "}
                · <code className="text-xs">{chunk.chunk_id}</code>
              </p>
            )}
          </div>
          <button onClick={onClose} aria-label="Close evidence" className="rounded-md px-2 py-1 text-xl text-slate-500 hover:bg-slate-100">
            ×
          </button>
        </div>
        <div className="space-y-4 p-4">
          {!chunk && remote.isLoading && <Spinner label="Loading chunk…" />}
          {!chunk && remote.isError && <ErrorBox error={remote.error} />}
          {chunk && (
            <>
              <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800">
                {span ? (
                  <>
                    {chunk.text.slice(0, span[0])}
                    <mark className="rounded bg-yellow-200 px-0.5">{chunk.text.slice(span[0], span[1])}</mark>
                    {chunk.text.slice(span[1])}
                  </>
                ) : (
                  chunk.text
                )}
              </p>
              {target.quote && !span && (
                <div className="rounded-lg bg-slate-100 p-3 text-sm">
                  <p className="mb-1 text-xs font-semibold text-slate-600">Quoted by the model (not found verbatim)</p>
                  <p className="italic text-slate-700">“{target.quote}”</p>
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                {doc?.source_url && (
                  <a
                    href={doc.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-lg bg-ink px-3 py-2 text-sm font-medium text-paper hover:bg-slate-700"
                  >
                    Open original article on PMC ↗
                  </a>
                )}
                <button
                  onClick={() => window.open(pdfUrl(chunk.doc_id, realPages ? chunk.page_start : undefined), "_blank")}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50"
                >
                  {realPages ? `Open PDF at page ${chunk.page_start}` : "View stored full text"}
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
