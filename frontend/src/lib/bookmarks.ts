import { useSyncExternalStore } from "react";

/** Starred runs, saved in this browser (localStorage). */
const KEY = "bloodboard.bookmarks";
const listeners = new Set<() => void>();
let cache: string[] | null = null;

function read(): string[] {
  if (cache) return cache;
  try {
    cache = JSON.parse(localStorage.getItem(KEY) ?? "[]");
  } catch {
    cache = [];
  }
  return cache!;
}

function write(ids: string[]) {
  cache = ids;
  try {
    localStorage.setItem(KEY, JSON.stringify(ids));
  } catch {
    /* storage blocked: keep in memory only */
  }
  listeners.forEach((l) => l());
}

export function toggleBookmark(id: string) {
  const ids = read();
  write(ids.includes(id) ? ids.filter((x) => x !== id) : [id, ...ids]);
}

export function useBookmarks(): string[] {
  return useSyncExternalStore((l) => (listeners.add(l), () => listeners.delete(l)), read);
}
