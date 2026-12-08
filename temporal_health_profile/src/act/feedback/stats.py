"""Panel statistics (designdoc2 FB11): reports/panel_stats.md. Humans tune persona and seat YAML from it; every
change re-runs the fixture suite. Robust to runs that lack reviews, passes or monitors."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from accum import config as p1config

MONITOR_KEYS = ["reask_keep", "reask_change", "reask_drop", "deference_without_evidence"]


def _final_plan(store, run: dict) -> dict | None:
    if run.get("final_plan_id"):
        p = store.plan(run["final_plan_id"])
        if p:
            return p
    for kind in ("final", "consolidated"):
        ps = store.plans(run["run_id"], kind)
        if ps:
            return ps[-1]["body"]
    return None


def compute(store) -> dict:
    runs = store.runs()
    reviews = store.reviews()
    by_run_reviews = defaultdict(list)
    for r in reviews:
        by_run_reviews[r["run_id"]].append(r["body"])
    doc_acc = defaultdict(lambda: [0, 0])     # doctor -> [accepted, reviewed]
    seat_acc = defaultdict(lambda: [0, 0])
    monitors = Counter()
    conflicts_total = entries_total = 0
    passes, depth_mix, tokens_by_depth = [], Counter(), defaultdict(list)
    for run in runs:
        depth = run.get("depth") or "unknown"
        depth_mix[depth] += 1
        used = (run.get("budget") or {}).get("used") or {}
        tok = int(used.get("input_tokens", 0)) + int(used.get("output_tokens", 0))
        if not tok:
            tok = sum(int(c.get("tokens_in", 0)) + int(c.get("tokens_out", 0)) for c in store.calls(run["run_id"]))
        tokens_by_depth[depth].append(tok)
        ps = run.get("passes") or []
        passes.append(len(ps))
        for p in ps:
            m = p.get("monitors") or {}
            for k in MONITOR_KEYS:
                monitors[k] += int(m.get(k, 0) or 0)
            monitors["conflicts"] += int(m.get("conflicts", 0) or 0)
            for route, n in (m.get("routes") or {}).items():
                monitors[f"route:{route}"] += int(n)
        plan = _final_plan(store, run)
        if not plan:
            continue
        entries = {e["entry_id"]: e for e in plan.get("entries", [])}
        entries_total += len(entries)
        conflicts_total += sum(1 for e in entries.values() if e.get("conflicts"))
        seat_of = {}
        for seat, ref in (run.get("seats") or {}).items():
            seat_of[str(ref).split("@")[0]] = str(seat)
        for body in by_run_reviews.get(run["run_id"], []):
            for d in body.get("items", []):
                e = entries.get(d.get("entry_id"))
                if not e:
                    continue
                accepted = d.get("decision") in ("accept", "edit")
                docs = {s[0] for p in e.get("panel_items", []) for s in (p.get("supporters") or [])}
                for doc in docs:
                    doc_acc[doc][1] += 1
                    doc_acc[doc][0] += int(accepted)
                    seat = seat_of.get(doc)
                    if seat:
                        seat_acc[seat][1] += 1
                        seat_acc[seat][0] += int(accepted)
    return {"runs": len(runs), "reviews": len(reviews), "doctor_acceptance": dict(doc_acc),
            "seat_acceptance": dict(seat_acc), "monitors": dict(monitors),
            "conflict_rate": (conflicts_total / entries_total) if entries_total else None,
            "passes_mean": mean(passes) if passes else None, "passes_max": max(passes) if passes else None,
            "depth_mix": dict(depth_mix),
            "tokens_by_depth": {d: mean(v) for d, v in tokens_by_depth.items() if v}}


def _rate(a: list[int]) -> str:
    return f"{a[0]}/{a[1]} ({a[0] / a[1]:.0%})" if a[1] else "n/a"


def panel_stats(store, path: str | Path | None = None) -> str:
    s = compute(store)
    lines = ["# Panel statistics", "", f"Runs: {s['runs']} · reviews: {s['reviews']}", "",
             "## Acceptance by doctor", "", "| Doctor | Accepted / reviewed |", "|---|---|"]
    lines += [f"| {d} | {_rate(a)} |" for d, a in sorted(s["doctor_acceptance"].items())] or ["| (no reviews) | |"]
    lines += ["", "## Acceptance by seat", "", "| Seat | Accepted / reviewed |", "|---|---|"]
    lines += [f"| {d} | {_rate(a)} |" for d, a in sorted(s["seat_acceptance"].items())] or ["| (no reviews) | |"]
    m = s["monitors"]
    lines += ["", "## Final loop", "",
              f"- Loop passes: mean {s['passes_mean'] if s['passes_mean'] is not None else 'n/a'}, "
              f"max {s['passes_max'] if s['passes_max'] is not None else 'n/a'}",
              f"- Conflicts seen across passes: {m.get('conflicts', 0)}",
              f"- Re-ask outcomes: keep {m.get('reask_keep', 0)}, change {m.get('reask_change', 0)}, "
              f"drop {m.get('reask_drop', 0)}",
              f"- deference_without_evidence: {m.get('deference_without_evidence', 0)}",
              f"- Routes: " + (", ".join(f"{k[6:]} {v}" for k, v in sorted(m.items()) if k.startswith("route:")) or "none"),
              f"- Conflict rate in final plans: "
              + (f"{s['conflict_rate']:.0%}" if s["conflict_rate"] is not None else "n/a"),
              "", "## Depth mix and cost", "", "| Depth | Runs | Mean tokens per run |", "|---|---|---|"]
    for d, n in sorted(s["depth_mix"].items()):
        t = s["tokens_by_depth"].get(d)
        lines.append(f"| {d} | {n} | {t:.0f} |" if t is not None else f"| {d} | {n} | n/a |")
    text = "\n".join(lines) + "\n"
    out = p1config.resolve_path(path or "reports/panel_stats.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    return text
