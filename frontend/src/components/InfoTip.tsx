import type { ReactNode } from "react";

/** Hover/focus explanation in a light mint overlay that matches the palette. */
export function InfoTip({ children, tip, align = "center" }: { children: ReactNode; tip: string; align?: "center" | "left" }) {
  return (
    <span className="group relative inline-flex cursor-help items-center gap-1 outline-none" tabIndex={0}>
      <span className="underline decoration-slate-300 decoration-dotted underline-offset-4">{children}</span>
      <span
        role="tooltip"
        className={`pointer-events-none absolute top-full z-50 mt-2 w-64 rounded-lg border border-[#a5d8bc] bg-[#e7f4eb] px-3 py-2 text-left font-sans text-xs font-normal normal-case leading-relaxed tracking-normal text-green-950 opacity-0 shadow-[0_8px_24px_rgba(26,57,42,0.18)] transition-opacity duration-150 group-hover:opacity-100 group-focus:opacity-100 ${align === "center" ? "left-1/2 -translate-x-1/2" : "left-0"}`}
      >
        {tip}
      </span>
    </span>
  );
}
