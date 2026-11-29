import { useMemo } from "react";
import { useDocuments } from "../api/hooks";
import type { DocumentSummary } from "../api/types";

/** doc_id -> document metadata (format, PMC citation, article URL). Cached by React Query. */
export function useDocLookup(): Record<string, DocumentSummary> {
  const docs = useDocuments();
  return useMemo(() => Object.fromEntries((docs.data ?? []).map((d) => [d.doc_id, d])), [docs.data]);
}

export const FORMAT_LABEL: Record<DocumentSummary["format"], string> = {
  original_pdf: "PubMed Central · original PDF",
  pmc_full_text: "PubMed Central · full text (text only, no figures)",
  upload: "Uploaded",
};

/** Page numbers are only meaningful for original PDFs; PMC full text is re-flowed text. */
export const hasRealPages = (d?: DocumentSummary) => !d || d.format !== "pmc_full_text";
