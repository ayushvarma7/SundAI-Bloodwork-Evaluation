import { useSyncExternalStore } from "react";

/** Who is reading: a clinician (all metrics and evidence) or a patient (plain-language next steps). */
export type ViewMode = "clinician" | "patient";
const KEY = "consensuslabs.mode";
const listeners = new Set<() => void>();
let mode: ViewMode | null = null;

function read(): ViewMode {
  if (mode) return mode;
  try {
    mode = localStorage.getItem(KEY) === "patient" ? "patient" : "clinician";
  } catch {
    mode = "clinician";
  }
  return mode;
}

export function setViewMode(m: ViewMode) {
  mode = m;
  try {
    localStorage.setItem(KEY, m);
  } catch {
    /* memory only */
  }
  listeners.forEach((l) => l());
}

export const useViewMode = () => useSyncExternalStore((l) => (listeners.add(l), () => listeners.delete(l)), read);
