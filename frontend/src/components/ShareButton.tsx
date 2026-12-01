import { useState } from "react";

export function ShareButton() {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(window.location.href);
          setCopied(true);
          setTimeout(() => setCopied(false), 1800);
        } catch {
          window.prompt("Copy this link", window.location.href);
        }
      }}
      className="rounded-full border border-slate-300 px-3 py-1 text-sm text-slate-700 transition-colors hover:bg-slate-50"
    >
      {copied ? "✓ Link copied" : "🔗 Copy link"}
    </button>
  );
}
