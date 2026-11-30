import { mockFetch } from "./mocks";
import { ApiError } from "./errors";

export { ApiError };
export const USE_MOCKS = import.meta.env.VITE_USE_MOCKS === "true";

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  if (USE_MOCKS) return mockFetch<T>(path, init);
  const res = await fetch(path, {
    ...init,
    headers: init?.body instanceof FormData ? init.headers : { "content-type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch { /* not json */ }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const pdfUrl = (docId: string, page?: number | null) =>
  `/api/corpus/documents/${encodeURIComponent(docId)}/pdf${page ? `#page=${page}` : ""}`;
