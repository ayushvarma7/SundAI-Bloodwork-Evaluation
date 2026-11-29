"""Agreement metrics and the run report (definitions in contracts/README.md)."""
import statistics
from collections import defaultdict

from ..models import ContestedAction, EvaluationReport, LeaderboardRow


def keys(plan) -> set[str]:
    return {a.key for a in plan.actions} if plan else set()


def jaccard(a: set, b: set) -> float:
    return 1.0 if not (a | b) else round(len(a & b) / len(a | b), 3)


def f1(pred: set, gold: set) -> float:
    if not pred and not gold:
        return 1.0
    tp = len(pred & gold)
    if tp == 0:
        return 0.0
    p, r = tp / len(pred), tp / len(gold)
    return round(2 * p * r / (p + r), 3)


def fleiss_kappa_binary(sets: list[set]) -> float | None:
    items = sorted(set().union(*sets))
    n, N = len(sets), len(items)
    if N < 2 or n < 2:
        return None
    counts = [[sum(1 for s in sets if it in s), sum(1 for s in sets if it not in s)] for it in items]
    return fleiss_from_counts(counts, n)


def fleiss_from_counts(counts: list[list[int]], n: int) -> float | None:
    """Fleiss' kappa for N items x 2 categories; counts[i] = [n_included, n_excluded], each summing to n."""
    N = len(counts)
    p_j = [sum(c[j] for c in counts) / (N * n) for j in range(2)]
    P_i = [(sum(x * x for x in c) - n) / (n * (n - 1)) for c in counts]
    P_bar, P_e = sum(P_i) / N, sum(p * p for p in p_j)
    if abs(1 - P_e) < 1e-9:
        return 1.0 if P_bar == 1 else None
    return round((P_bar - P_e) / (1 - P_e), 3)


def case_metrics(reference_plan, doctor_plans: dict, expected: set | None):
    """doctor_plans: doctor_id -> Plan (only successful ones)."""
    ids = list(doctor_plans)
    ks = {d: keys(p) for d, p in doctor_plans.items()}
    ref = keys(reference_plan)
    pj = {a: {b: jaccard(ks[a], ks[b]) for b in ids} for a in ids}
    tf = defaultdict(dict)
    for d, p in doctor_plans.items():
        for a in p.actions:
            tf[a.key][d] = a.timeframe_days
    spreads = [max(v) - min(v) for v in
               ([t for t in m.values() if t is not None] for m in tf.values()) if len(v) >= 2]
    ref_top = reference_plan.actions[0].key if reference_plan and reference_plan.actions else None
    tops = [p.actions[0].key if p.actions else None for p in doctor_plans.values()]
    disagreements = []
    for k in sorted(set().union(*ks.values()) if ks else []):
        inc = [d for d in ids if k in ks[d]]
        if 0 < len(inc) < len(ids):
            disagreements.append({"action_key": k, "included_by": inc,
                                  "excluded_by": [d for d in ids if d not in inc],
                                  "timeframes": {d: tf[k].get(d) for d in ids}})
    metrics = {
        "pairwise_jaccard": pj,
        "fleiss_kappa": fleiss_kappa_binary(list(ks.values())),
        "f1_vs_reference": {d: f1(ks[d], ref) for d in ids},
        "f1_vs_expected": {d: f1(ks[d], expected) for d in ids} if expected else None,
        "timeframe_spread_days": statistics.median(spreads) if spreads else None,
        "top_priority_agreement": round(sum(t == ref_top for t in tops) / len(tops), 3) if tops else 0.0,
    }
    return metrics, disagreements


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 3) if xs else None


def build_report(run, doctors) -> EvaluationReport:
    done = [c for c in run.cases if c.status == "done" and c.metrics is not None]
    names = {d.doctor_id: d.name for d in doctors}
    ids = [d for d in names if any(dp.doctor_id == d for c in done for dp in c.doctor_plans)]
    n = len(done)

    rows = []
    for d in ids:
        dps = [dp for c in done for dp in c.doctor_plans if dp.doctor_id == d and dp.plan is not None]
        judge = _mean([s.overall for c in done for s in (c.judge or []) if s.doctor_id == d])
        f1_ref = _mean([c.metrics.f1_vs_reference.get(d) for c in done]) or 0.0
        f1_exp = _mean([c.metrics.f1_vs_expected.get(d) for c in done if c.metrics.f1_vs_expected])
        validity = _mean([dp.validation.citation_validity for dp in dps if dp.validation]) or 0.0
        coverage = _mean([dp.validation.citation_coverage for dp in dps if dp.validation]) or 0.0
        hits = sum(len(dp.validation.diagnostic_language_hits) for dp in dps if dp.validation)
        days = [a.timeframe_days for dp in dps for a in dp.plan.actions if a.timeframe_days is not None]
        terms = [f1_ref, validity, 1 - min(1, hits / max(n, 1))]
        if judge is not None:
            terms.append(judge / 5)
        rows.append(LeaderboardRow(
            doctor_id=d, name=names[d], composite=round(sum(terms) / len(terms), 3),
            judge_overall=judge, f1_vs_reference=f1_ref, f1_vs_expected=f1_exp,
            citation_validity=validity, citation_coverage=coverage, diagnostic_language_hits=hits,
            mean_actions=_mean([len(dp.plan.actions) for dp in dps]) or 0.0,
            median_timeframe_days=statistics.median(days) if days else None,
        ))
    rows.sort(key=lambda r: -r.composite)

    matrix = {a: {b: _mean([c.metrics.pairwise_jaccard.get(a, {}).get(b) for c in done]) or 0.0
                  for b in ids} for a in ids}
    kappas = [c.metrics.fleiss_kappa for c in done if c.metrics.fleiss_kappa is not None]

    rates: dict[str, list[float]] = defaultdict(list)
    for c in done:
        plans = [dp.plan for dp in c.doctor_plans if dp.plan is not None]
        if not plans:
            continue
        for k in set().union(*(keys(p) for p in plans)):
            rates[k].append(sum(k in keys(p) for p in plans) / len(plans))
    contested = sorted(
        (ContestedAction(action_key=k, n_cases=len(v), mean_inclusion_rate=round(sum(v) / len(v), 3))
         for k, v in rates.items()),
        key=lambda x: (abs(x.mean_inclusion_rate - 0.5), -x.n_cases, x.action_key),
    )[:10]
    return EvaluationReport(n_cases=n, leaderboard=rows, agreement_matrix=matrix,
                            mean_fleiss_kappa=round(sum(kappas) / len(kappas), 3) if kappas else None,
                            most_contested_actions=contested)
