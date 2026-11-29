import { useState } from "react";
import { useUploadDocument } from "../api/hooks";
import { Card } from "./Card";
import { ErrorBox } from "./ErrorBox";

export function PdfUpload() {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const up = useUploadDocument();
  return (
    <Card title="Add a paper">
      <div className="space-y-2">
        <input
          type="file"
          accept="application/pdf"
          aria-label="PDF file"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          className="block w-full text-sm file:mr-3 file:rounded-md file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:text-sm"
        />
        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Title (optional)"
          aria-label="Title"
          className="w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm"
        />
        <button
          disabled={!file || up.isPending}
          onClick={() => file && up.mutate({ file, title: title || undefined })}
          className="rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
        >
          {up.isPending ? "Indexing…" : "Add to library"}
        </button>
        {up.data && (
          <p className="text-sm text-green-700">
            ✓ Indexed: {up.data.title} ({up.data.n_chunks} chunks)
          </p>
        )}
        {up.isError && <ErrorBox error={up.error} />}
      </div>
    </Card>
  );
}
