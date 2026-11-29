import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "./client";
import type {
  Analysis, CaseSummary, Chunk, Doctor, DocumentSummary, EvaluationRequest, EvaluationRun,
  EvaluationRunSummary, Health, IngestResponse, PatientCase, SearchHit,
} from "./types";

const json = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });
const enc = encodeURIComponent;

export const useHealth = () =>
  useQuery({ queryKey: ["health"], queryFn: () => api<Health>("/api/health"), refetchInterval: 10000 });

export const useDocuments = () =>
  useQuery({ queryKey: ["documents"], queryFn: () => api<DocumentSummary[]>("/api/corpus/documents") });

export function useUploadDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ file, title }: { file: File; title?: string }) => {
      const fd = new FormData();
      fd.append("file", file);
      if (title) fd.append("title", title);
      return api<DocumentSummary>("/api/corpus/documents", { method: "POST", body: fd });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["documents"] });
      qc.invalidateQueries({ queryKey: ["health"] });
    },
  });
}

export const useChunk = (id: string | null) =>
  useQuery({ queryKey: ["chunk", id], queryFn: () => api<Chunk>(`/api/corpus/chunks/${enc(id!)}`), enabled: !!id });

export const useSearch = () =>
  useMutation({ mutationFn: (body: { query: string; k: number }) => api<SearchHit[]>("/api/corpus/search", json(body)) });

export const useCases = () => useQuery({ queryKey: ["cases"], queryFn: () => api<CaseSummary[]>("/api/cases") });

export function useIngest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (raw: unknown) => api<IngestResponse>("/api/cases", json(raw)),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["cases"] }),
  });
}

export const useCase = (id: string) =>
  useQuery({ queryKey: ["case", id], queryFn: () => api<PatientCase>(`/api/cases/${enc(id)}`) });

export const useAnalysis = (id: string) =>
  useQuery({
    queryKey: ["analysis", id],
    retry: false,
    queryFn: async () => {
      try {
        return await api<Analysis>(`/api/cases/${enc(id)}/analysis`);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null; // not analyzed yet
        throw e;
      }
    },
  });

export function useAnalyze(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<Analysis>(`/api/cases/${enc(id)}/analyze`, { method: "POST" }),
    onSuccess: (data) => {
      qc.setQueryData(["analysis", id], data);
      qc.invalidateQueries({ queryKey: ["cases"] });
    },
  });
}

// Display-only: doctor identity colors tuned to the app palette (the API's colors are the fallback).
const DOCTOR_COLOR: Record<string, string> = {
  d1_guideline: "#346a50",
  d2_busy_pcp: "#c08a3e",
  d3_proactive: "#b5543c",
  d4_conservative: "#5b8f94",
  d5_patient_centered: "#7a5c8e",
};

export const useDoctors = () =>
  useQuery({
    queryKey: ["doctors"],
    queryFn: () => api<Doctor[]>("/api/doctors"),
    staleTime: Infinity,
    select: (ds) => ds.map((d) => ({ ...d, color: DOCTOR_COLOR[d.doctor_id] ?? d.color })),
  });

export const useEvaluations = () =>
  useQuery({ queryKey: ["evaluations"], queryFn: () => api<EvaluationRunSummary[]>("/api/evaluations") });

export function useStartEvaluation() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  return useMutation({
    mutationFn: (body: EvaluationRequest) => api<EvaluationRunSummary>("/api/evaluations", json(body)),
    onSuccess: (run) => {
      qc.invalidateQueries({ queryKey: ["evaluations"] });
      navigate(`/evaluate/${run.run_id}`);
    },
  });
}

export const useEvaluation = (runId: string) =>
  useQuery({
    queryKey: ["evaluation", runId],
    queryFn: () => api<EvaluationRun>(`/api/evaluations/${enc(runId)}`),
    refetchInterval: (q) => (["queued", "running"].includes(q.state.data?.status ?? "queued") ? 2000 : false),
  });
