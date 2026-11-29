import clsx from "clsx";
import type { ReactNode } from "react";

export type BadgeColor = "slate" | "red" | "amber" | "green" | "blue" | "violet";

const COLORS: Record<BadgeColor, string> = {
  slate: "bg-wash text-body ring-line",
  red: "bg-red-50 text-red-700 ring-red-200",
  amber: "bg-amber-50 text-amber-800 ring-amber-200",
  green: "bg-mint-pale text-mint-ink ring-green-200",
  blue: "bg-blue-50 text-accent ring-blue-200",
  violet: "bg-violet-50 text-violet-700 ring-violet-200",
};

export function Badge({
  color = "slate",
  children,
  className,
  title,
}: {
  color?: BadgeColor;
  children: ReactNode;
  className?: string;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={clsx(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset whitespace-nowrap",
        COLORS[color],
        className,
      )}
    >
      {children}
    </span>
  );
}
