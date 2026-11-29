import { useState } from "react";
import { Link } from "react-router-dom";
import example from "@contracts/examples/case_input_freeform.json";
import { useIngest } from "../api/hooks";
import { Card } from "./Card";
import { ErrorBox } from "./ErrorBox";

export function JsonDropzone() {
  const [text, setText] = useState("");
  const [parseError, setParseError] = useState<string | null>(null);
  const ingest = useIngest();

  const onFile = async (f: File | undefined) => {
    if (f) setText(await f.text());
  };

  const upload = () => {
    setParseError(null);
    ingest.reset();
    let parsed: unknown;
    try {
      parsed = JSON.parse(text);
    } catch (e) {
      setParseError((e as Error).message);
      return;
    }
    ingest.mutate(parsed);
  };

  return (
    <Card title="Upload cases (JSON)">
      <textarea
        aria-label="Case JSON"
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={12}
        spellCheck={false}
        placeholder='{"cases": [ ... ]}'
        className="w-full rounded-md border border-slate-300 p-2 font-mono text-xs focus:border-blue-500 focus:outline-none"
      />
      <p className="mt-1 text-xs text-slate-500">
        Any JSON works: one patient object, an array, or {'{"cases": [...]}'}. Unknown fields are kept.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <label className="cursor-pointer text-sm text-blue-600 hover:underline">
          or choose a .json file
          <input type="file" accept=".json,application/json" className="sr-only" onChange={(e) => onFile(e.target.files?.[0])} />
        </label>
        <button
          onClick={() => setText(JSON.stringify(example, null, 2))}
          className="ml-auto rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50"
        >
          Load example
        </button>
        <button
          onClick={upload}
          disabled={!text.trim() || ingest.isPending}
          className="rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
        >
          {ingest.isPending ? "Uploading…" : "Upload"}
        </button>
      </div>

      {parseError && <p className="mt-3 rounded-md bg-red-50 p-2 text-sm text-red-700">Invalid JSON: {parseError}</p>}
      {ingest.isError && (
        <div className="mt-3">
          <ErrorBox error={ingest.error} />
        </div>
      )}
      {ingest.data && (
        <div className="mt-3 space-y-2">
          <div className="rounded-md border border-green-200 bg-green-50 p-3 text-sm text-green-800">
            <p className="font-semibold">Added {ingest.data.cases.length} case(s)</p>
            <ul className="mt-1 list-disc pl-5">
              {ingest.data.cases.map((c) => (
                <li key={c.case_id}>
                  <Link to={`/cases/${c.case_id}`} className="underline">
                    {c.label}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
          {ingest.data.warnings.length > 0 && (
            <ul className="list-disc rounded-md border border-amber-200 bg-amber-50 p-3 pl-8 text-sm text-amber-900">
              {ingest.data.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}
