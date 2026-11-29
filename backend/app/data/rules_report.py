"""Run the guideline rules over EVERY stored case and summarise the results.

    uv run python -m app.data.rules_report        (or: make rules-report)

Writes storage/reports/rules_report.json and prints:
  - per dataset: cases evaluated, errors, cases with no rule, how often each rule fires
  - synthetic: the rule sequence across visits for each scenario, and how many patients follow it
Uses the engine directly (no evidence lookup, no LLM), so ~10k cases take seconds.
"""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict

from .. import storage
from ..cases.ingest import all_cases
from ..guideline.engine import plan as guideline_plan
from ..guideline.rules import load_rules
from ..models import now
from ..rag.rules_plan import case_to_panel

# Rules that fire on almost every diabetic visit; hidden from the scenario sequences for readability
NOISY = {"DM_STATIN_START", "DM_KIDNEY_ANNUAL", "DM_LIPID_ANNUAL", "NORMAL_RESCREEN", "DM_BP", "DM_STATIN_INTENSIFY"}


def dataset_of(case) -> str:
    if case.extra.get("synthetic") or case.case_id.startswith("syn-"):
        return "synthetic"
    if case.source.startswith("nhanes"):
        return "nhanes"
    return "other"


def build_report() -> dict:
    t = time.time()
    per = defaultdict(lambda: {"cases": 0, "errors": 0, "no_rule": 0, "rules": Counter()})
    series: dict[str, list[tuple[int, tuple[str, ...]]]] = defaultdict(list)
    scenario_of: dict[str, str] = {}
    error_examples = []
    for case in all_cases():
        ds = dataset_of(case)
        d = per[ds]
        d["cases"] += 1
        try:
            fired = sorted({f["rule_id"] for f in guideline_plan(case_to_panel(case))["findings"]})
        except Exception as e:  # record, never stop the report
            d["errors"] += 1
            if len(error_examples) < 5:
                error_examples.append(f"{case.case_id}: {e}")
            continue
        d["no_rule"] += not fired
        d["rules"].update(fired)
        if ds == "synthetic":
            sid = case.extra.get("series_id", case.case_id.rsplit("-v", 1)[0])
            scenario_of[sid] = case.extra.get("scenario", "?")
            series[sid].append((int(case.extra.get("visit", 0)), tuple(r for r in fired if r not in NOISY)))

    scenarios = defaultdict(list)
    for sid, visits in series.items():
        path = " → ".join(",".join(r) or "—" for _, r in sorted(visits))
        scenarios[scenario_of[sid]].append(path)
    scenario_summary = {}
    for sc, paths in sorted(scenarios.items()):
        modal, n = Counter(paths).most_common(1)[0]
        scenario_summary[sc] = {"patients": len(paths), "modal_path": modal, "patients_on_modal_path": n}

    all_rules = [r.rule_id for r in load_rules()]
    datasets = {ds: {"cases": d["cases"], "errors": d["errors"], "no_rule": d["no_rule"],
                     "rules": {r: d["rules"].get(r, 0) for r in all_rules}} for ds, d in per.items()}
    never = [r for r in all_rules if not any(d["rules"].get(r) for d in per.values())]
    report = {"generated_at": now().isoformat(), "rule_count": len(all_rules), "seconds": round(time.time() - t, 1),
              "datasets": datasets, "rules_never_fired": never, "synthetic_scenarios": scenario_summary,
              "error_examples": error_examples}
    storage.write_json(storage.path("reports", "rules_report.json"), report)
    return report


def main() -> None:
    r = build_report()
    print(f"{r['rule_count']} rules evaluated in {r['seconds']}s\n")
    names = list(r["datasets"])
    print(f"{'':24s}" + "".join(f"{n:>12s}" for n in names))
    for key in ("cases", "errors", "no_rule"):
        print(f"{key:24s}" + "".join(f"{r['datasets'][n][key]:>12d}" for n in names))
    print()
    for rule in r["datasets"][names[0]]["rules"]:
        print(f"{rule:24s}" + "".join(f"{r['datasets'][n]['rules'][rule]:>12d}" for n in names))
    print(f"\nrules that never fired on any case: {r['rules_never_fired'] or 'none'}")
    if r["synthetic_scenarios"]:
        print("\nsynthetic scenarios (visit-by-visit rules; routine statin/BP/kidney-order rules hidden):")
        for sc, s in r["synthetic_scenarios"].items():
            print(f"  {sc:28s} {s['patients_on_modal_path']}/{s['patients']}  {s['modal_path']}")
    if r["error_examples"]:
        print("\nerrors:", *r["error_examples"], sep="\n  ")
    print(f"\nsaved: storage/reports/rules_report.json")


if __name__ == "__main__":
    main()
