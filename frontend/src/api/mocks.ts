import { ApiError } from "./errors";
import health from "@contracts/examples/health.json";
import documents from "@contracts/examples/documents.json";
import chunk from "@contracts/examples/chunk.json";
import searchHits from "@contracts/examples/search_hits.json";
import cases from "@contracts/examples/cases.json";
import ingestResponse from "@contracts/examples/ingest_response.json";
import caseEx from "@contracts/examples/case.json";
import analysis from "@contracts/examples/analysis.json";
import doctors from "@contracts/examples/doctors.json";
import evaluations from "@contracts/examples/evaluations.json";
import evaluationStarted from "@contracts/examples/evaluation_started.json";
import evaluationRunning from "@contracts/examples/evaluation_running.json";
import evaluationDone from "@contracts/examples/evaluation_done.json";

const evalCalls = new Map<string, number>();
const clinician = new Map<string, unknown>();
const clone = <T,>(x: T): T => structuredClone(x);

export async function mockFetch<T>(path: string, init?: RequestInit): Promise<T> {
  await new Promise((r) => setTimeout(r, 300));
  const method = (init?.method ?? "GET").toUpperCase();
  const p = path.split("?")[0];
  let m: RegExpMatchArray | null;
  const out = (x: unknown) => x as T;

  if (method === "GET" && p === "/api/health") return out(clone(health));
  if (p === "/api/corpus/documents") {
    if (method === "GET") return out(clone(documents));
    if (method === "POST") return out({ ...clone(documents[0]), doc_id: "up_mock", source: "upload" });
  }
  if (method === "GET" && (m = p.match(/^\/api\/corpus\/chunks\/(.+)$/)))
    return out({ ...clone(chunk), chunk_id: decodeURIComponent(m[1]) });
  if (method === "POST" && p === "/api/corpus/search") return out(clone(searchHits));
  if (method === "GET" && p === "/api/cases/page") {
    const qs = new URLSearchParams(path.split("?")[1] ?? "");
    const q = (qs.get("q") ?? "").toLowerCase();
    const offset = Number(qs.get("offset") ?? 0), limit = Number(qs.get("limit") ?? 20);
    const hits = clone(cases).filter((c) => !q || c.label.toLowerCase().includes(q) || c.case_id.toLowerCase().includes(q));
    const counts = { all: hits.length, featured: 0, nhanes: 0, synthetic: 0, other: hits.length };
    return out({ items: hits.slice(offset, offset + limit), total: hits.length, offset, limit, counts });
  }
  if (p === "/api/cases") {
    if (method === "GET") return out(clone(cases));
    if (method === "POST") return out(clone(ingestResponse));
  }
  if ((m = p.match(/^\/api\/cases\/([^/]+)\/(analyze|analysis)$/))) {
    const ok = (m[2] === "analyze" && method === "POST") || (m[2] === "analysis" && method === "GET");
    if (ok) return out({ ...clone(analysis), case_id: decodeURIComponent(m[1]) });
  }
  if (method === "GET" && (m = p.match(/^\/api\/cases\/([^/]+)$/)))
    return out({ ...clone(caseEx), case_id: decodeURIComponent(m[1]) });
  if (method === "GET" && p === "/api/doctors") return out(clone(doctors));
  if (p === "/api/evaluations") {
    if (method === "GET") return out(clone(evaluations));
    if (method === "POST") return out(clone(evaluationStarted));
  }
  if (method === "GET" && (m = p.match(/^\/api\/evaluations\/([^/]+)$/))) {
    const id = decodeURIComponent(m[1]);
    const n = (evalCalls.get(id) ?? 0) + 1;
    evalCalls.set(id, n);
    if (n <= 2) {
      const r = clone(evaluationRunning);
      r.run_id = id;
      if (n === 2) r.progress.done = Math.min(r.progress.total, r.progress.done + 1);
      return out(r);
    }
    return out({ ...clone(evaluationDone), run_id: id });
  }
  // Clinician reviews: kept in memory for the demo (lost on reload).
  if ((m = p.match(/^\/api\/evaluations\/([^/]+)\/cases\/([^/]+)\/clinician$/))) {
    const key = `${m[1]}/${m[2]}`;
    if (method === "GET") {
      const r = clinician.get(key);
      if (!r) throw new ApiError(404, "no clinician review yet");
      return out(clone(r));
    }
    if (method === "PUT") {
      const r = { ...JSON.parse(String(init?.body ?? "{}")), run_id: decodeURIComponent(m[1]), case_id: decodeURIComponent(m[2]), updated_at: new Date().toISOString() };
      clinician.set(key, r);
      return out(clone(r));
    }
    if (method === "DELETE") {
      clinician.delete(key);
      return out(undefined);
    }
  }
  throw new ApiError(404, "mock: no route");
}
