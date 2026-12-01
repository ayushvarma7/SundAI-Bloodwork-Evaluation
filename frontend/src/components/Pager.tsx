import { useEffect, useState } from "react";

export const PAGE_SIZES = [10, 20, 50, 100];

/** Client-side paging: 20 rows per page by default; resets to page 1 when the list changes size. */
export function usePager<T>(items: T[], initialSize = 20) {
  const [size, setSize] = useState(initialSize);
  const [page, setPage] = useState(0);
  const pages = Math.max(1, Math.ceil(items.length / size));
  useEffect(() => setPage(0), [items.length, size]);
  const p = Math.min(page, pages - 1);
  return {
    rows: items.slice(p * size, p * size + size),
    page: p, pages, size, total: items.length,
    setPage, setSize,
  };
}

type PagerState = { page: number; pages: number; size: number; total: number; setPage: (p: number) => void; setSize: (n: number) => void };

/** Paging state for lists the server pages: you pass the total the server reports. */
export function useServerPager(initialSize = 20) {
  const [size, setSizeRaw] = useState(initialSize);
  const [page, setPage] = useState(0);
  return {
    page, size, offset: page * size, setPage,
    setSize: (n: number) => { setSizeRaw(n); setPage(0); },
    state: (total: number): PagerState => ({
      page, size, total, pages: Math.max(1, Math.ceil(total / size)), setPage,
      setSize: (n: number) => { setSizeRaw(n); setPage(0); },
    }),
  };
}

export function Pager({ pager, label = "rows" }: { pager: PagerState; label?: string }) {
  const { page, pages, size, total, setPage, setSize } = pager;
  if (total === 0) return null;
  const from = page * size + 1;
  const to = Math.min(total, from + size - 1);
  const btn = "h-8 min-w-8 rounded-md border border-slate-300 px-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-40 disabled:hover:bg-transparent";
  return (
    <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-sm text-slate-600">
      <span className="tabular-nums">
        {from.toLocaleString()}–{to.toLocaleString()} of {total.toLocaleString()} {label}
      </span>
      <div className="flex items-center gap-2">
        <label className="flex items-center gap-1.5">
          Per page
          <select
            value={size}
            onChange={(e) => setSize(Number(e.target.value))}
            className="rounded-md border border-slate-300 bg-white px-2 py-1 text-sm"
          >
            {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <button type="button" className={btn} disabled={page === 0} onClick={() => setPage(0)} aria-label="First page">«</button>
        <button type="button" className={btn} disabled={page === 0} onClick={() => setPage(page - 1)} aria-label="Previous page">‹</button>
        <span className="tabular-nums">Page {page + 1} of {pages.toLocaleString()}</span>
        <button type="button" className={btn} disabled={page >= pages - 1} onClick={() => setPage(page + 1)} aria-label="Next page">›</button>
        <button type="button" className={btn} disabled={page >= pages - 1} onClick={() => setPage(pages - 1)} aria-label="Last page">»</button>
      </div>
    </div>
  );
}
