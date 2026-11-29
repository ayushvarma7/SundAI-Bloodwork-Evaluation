export const fmtDate = (iso: string | null | undefined) =>
  iso
    ? new Date(iso.length === 10 ? iso + "T00:00:00" : iso).toLocaleDateString("en-US", {
        month: "short",
        day: "numeric",
        year: "numeric",
      })
    : "—";

export function fmtDays(n: number | null | undefined) {
  if (n == null) return "ongoing";
  const plural = (v: number, u: string) => `in ${v} ${u}${v === 1 ? "" : "s"}`;
  if (n >= 365 && n % 365 < 30) return plural(Math.round(n / 365), "year");
  if (n >= 28) return plural(Math.round(n / 30), "month");
  if (n >= 7) return plural(Math.round(n / 7), "week");
  return plural(n, "day");
}

export const pct = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 100)}%`);
export const num = (x: number | null | undefined, d = 1) => (x == null ? "—" : x.toFixed(d));
export const usd = (x: number) => `$${x.toFixed(2)}`;
