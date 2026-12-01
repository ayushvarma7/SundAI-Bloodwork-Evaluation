/** Synthetic patients have one case per visit: <series_id>-v<n>, label ends with "visit n/N". */
export function seriesOf(caseId: string, label?: string, nVisits?: number) {
  const m = caseId.match(/^(.*)-v(\d+)$/);
  if (!m) return null;
  const total = nVisits ?? Number(label?.match(/visit \d+\/(\d+)/)?.[1] ?? 0);
  if (!total || total < 2) return null;
  const visit = Number(m[2]);
  return { id: m[1], visit, total, caseIdFor: (v: number) => `${m[1]}-v${v}` };
}
