/** Normalize text and keep a map from each normalized char index → original index. */
function normalize(s: string): { norm: string; map: number[] } {
  let norm = "";
  const map: number[] = [];
  let lastSpace = true;
  for (let i = 0; i < s.length; i++) {
    let ch = s[i].toLowerCase();
    if (ch === "≥") ch = ">=";
    else if (ch === "≤") ch = "<=";
    else if (/[‐-―−]/.test(ch)) ch = "-";
    if (/\s/.test(ch)) {
      if (lastSpace) continue;
      ch = " ";
      lastSpace = true;
    } else lastSpace = false;
    for (const c of ch) {
      norm += c;
      map.push(i);
    }
  }
  return { norm, map };
}

export function findQuote(text: string, quote: string): [number, number] | null {
  if (!quote.trim()) return null;
  const t = normalize(text);
  const q = normalize(quote).norm.trim();
  const toOrig = (s: number, len: number): [number, number] => [t.map[s], t.map[s + len - 1] + 1];

  const exact = t.norm.indexOf(q);
  if (exact >= 0) return toOrig(exact, q.length);

  // Fallback: longest leading run (from the first 8 words) that matches.
  const words = q.split(" ").slice(0, 8);
  for (let n = words.length; n >= 3; n--) {
    const sub = words.slice(0, n).join(" ");
    const at = t.norm.indexOf(sub);
    if (at >= 0) return toOrig(at, sub.length);
  }
  return null;
}
