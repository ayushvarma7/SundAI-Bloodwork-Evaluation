import clsx from "clsx";
import type { ReactNode } from "react";

export function Card({
  title,
  actions,
  children,
  className,
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={clsx(
        "min-w-0 rounded-2xl border border-line bg-white p-5 shadow-[0_1px_2px_rgba(24,25,23,0.04),0_8px_24px_-12px_rgba(24,25,23,0.08)]",
        className,
      )}
    >
      {(title || actions) && (
        <header className="mb-4 flex flex-wrap items-center justify-between gap-2">
          {title && <h2 className="font-serif text-xl leading-tight text-ink">{title}</h2>}
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}
