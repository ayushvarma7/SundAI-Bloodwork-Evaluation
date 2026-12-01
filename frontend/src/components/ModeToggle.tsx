import clsx from "clsx";
import { setViewMode, useViewMode, type ViewMode } from "../lib/viewMode";

const OPTS: { id: ViewMode; label: string }[] = [
  { id: "patient", label: "Patient" },
  { id: "clinician", label: "Clinician" },
];

export function ModeToggle() {
  const mode = useViewMode();
  return (
    <div role="radiogroup" aria-label="View mode" className="flex rounded-full border border-line bg-wash p-0.5 text-xs">
      {OPTS.map((o) => (
        <button
          key={o.id}
          type="button"
          role="radio"
          aria-checked={mode === o.id}
          onClick={() => setViewMode(o.id)}
          className={clsx(
            "rounded-full px-3 py-1 font-medium transition-colors",
            mode === o.id ? "bg-accent text-paper shadow-sm" : "text-body hover:text-ink",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
