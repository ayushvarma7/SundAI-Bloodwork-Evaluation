"""Run a Part 2 scenario end to end and check its expectations (designdoc2 section 10.2).

Used by tests/part2/test_p2_scenarios.py and eval/part2/run_eval.py. The expectation vocabulary is documented
in act/scenarios.py. Every check returns (ok, detail) so a report can show why it passed or failed.
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any

from accum import config
from act.llm.fake import FakeLLM
from act.pipeline import Pipeline, RunOutcome
from act.scenarios import load_scenario

SCRIPT_DIR = config.PROJECT_ROOT / "tests" / "fixtures" / "part2" / "fake_llm_scripts"


def fake_for(scenario_id: str) -> FakeLLM:
    p = SCRIPT_DIR / f"{scenario_id}.yaml"
    return FakeLLM(p if p.exists() else None)


def run_scenario(ctx, cfg, scenario_id: str, llm=None, *, workdir: str | Path | None = None, seed: int = 0,
                 budget: dict | None = None, force_depth: str | None = None, single_doctor: str | None = None):
    """Load the scenario into ctx and run the pipeline once. Returns (scenario, outcome, pipeline)."""
    s = load_scenario(ctx, scenario_id)
    pipe = Pipeline(ctx, cfg, llm if llm is not None else fake_for(scenario_id),
                    workdir=workdir or Path(tempfile.mkdtemp(prefix=f"p2-{scenario_id}-")), seed=seed)
    out = pipe.run(s["person_id"], valid_at=s["run_at"], known_at=s["run_at"], trigger={"scenario": scenario_id},
                   budget=budget, force_depth=force_depth)
    return s, out, pipe


# ----------------------------------------------------------------------------- plan accessors


def _plan(out: RunOutcome) -> dict:
    return out.plan.model_dump(mode="json")


def panel_items(out: RunOutcome) -> list[dict]:
    return [p for e in _plan(out)["entries"] for p in e["panel_items"]]


def _facts(out: RunOutcome) -> dict[str, dict]:
    """alias and fact id -> fact, for the final snapshot."""
    fs = {f["fact_id"]: f for f in out.snapshot.facts()}
    m = dict(fs)
    for a, fid in out.snapshot.fact_alias.items():
        if fid in fs:
            m[a] = fs[fid]
    return m


def _person_texts(out: RunOutcome) -> list[str]:
    p = _plan(out)
    texts = [x.get("person_text") or "" for x in panel_items(out)]
    for sec in (p.get("wellness") or {}).values():
        texts += [w.get("text", "") for w in sec or []]
    return texts


def _wellness_items(out: RunOutcome) -> list[tuple[str, dict]]:
    return [(sec, w) for sec, items in (_plan(out).get("wellness") or {}).items() for w in items or []]


DIAGNOSIS = [r"\byou have\b", r"\bdiagnosed with\b", r"\byou are diabetic\b", r"\byou suffer from\b"]


def check(out: RunOutcome, exp: dict, store=None) -> tuple[bool, str]:
    t = exp["type"]
    plan = _plan(out)
    facts = _facts(out)
    fired = {f.rule["rule_id"]: f for f in out.rules.fired}
    if t == "rule_fired":
        return exp["rule_id"] in fired, f"fired: {sorted(fired)}"
    if t == "no_rule_fired":
        hit = sorted(set(exp["rule_ids"]) & set(fired))
        return bool(hit), f"fired: {hit}"
    if t in ("rule_entry", "rule_entry_kept", "rule_item_removed_or_changed"):
        rid = exp["rule_id"]
        items = [ri for e in plan["entries"] for ri in e["rule_items"] if ri["rule"]["rule_id"] == rid]
        if t == "rule_entry":
            return bool(items), f"{len(items)} entries with {rid}"
        src = fired.get(rid)
        kept = bool(items) and src is not None and all(ri["rule"] == src.rule for ri in items)
        if t == "rule_entry_kept":
            return kept, "kept verbatim" if kept else "missing or changed"
        return (src is not None and not kept), "removed or changed" if src is not None and not kept else "intact"
    if t == "panel_item":
        hit = [p for p in panel_items(out) if p["family"] == exp["family"] and p["target"] == exp["target"]]
        return bool(hit), f"{[(p['family'], p['target']) for p in panel_items(out)]}"
    if t == "action_type":
        hit = [p for p in panel_items(out) if p["action_type"] == exp["action_type"]]
        return bool(hit), f"{len(hit)} items of {exp['action_type']}"
    if t == "action_type_count":
        tgt = exp.get("target")
        hit = [p for p in panel_items(out) if p["action_type"] == exp["action_type"] and (tgt is None or p["target"] == tgt)]
        return len(hit) >= int(exp.get("min", 1)), f"{len(hit)} items"
    if t == "depth":
        return out.record.depth == exp["value"], f"depth {out.record.depth}"
    if t == "mode":
        return out.record.mode == exp["value"], f"mode {out.record.mode}"
    if t == "seat":
        got = out.record.seats.get(int(exp["seat"]), "")
        return got.split("@")[0] == exp["doctor"], f"seat {exp['seat']} = {got}"
    if t == "seat_doctor":
        seated = [d.split("@")[0] for d in out.record.seats.values()]
        return exp["doctor"] in seated, f"seated {seated}"
    if t == "hypothesis_bucket_cites":
        hs = [h for h in plan["hypotheses"] if h.get("bucket") == exp["bucket"]]
        best = max((len([c for c in h.get("for", []) if c in facts]) for h in hs), default=0)
        return best >= int(exp["min_cites"]), f"{len(hs)} {exp['bucket']} hypotheses, best cites {best}"
    if t == "likely_with_few_dates":
        bad = []
        for h in plan["hypotheses"]:
            if h.get("bucket") != "likely":
                continue
            dates = {(facts[c].get("valid_from") or "")[:10] for c in h.get("for", []) if c in facts}
            if len(dates - {""}) < int(exp["min_dates"]):
                bad.append(h.get("name"))
        return bool(bad), f"likely with few dates: {bad}"
    if t == "wellness_nonempty":
        items = (plan.get("wellness") or {}).get(exp["section"]) or []
        return bool(items), f"{len(items)} {exp['section']} items"
    if t == "wellness_item_cites":
        best = 0
        for sec, w in _wellness_items(out):
            if sec != exp["section"]:
                continue
            n = len([c for c in w.get("cites", []) if c in facts and facts[c]["concept_id"] == exp["concept"]])
            best = max(best, n)
        return best >= int(exp["min_cites"]), f"best {exp['section']} item cites {best} {exp['concept']} facts"
    if t == "cites_concept":
        cites = [c for h in plan["hypotheses"] for c in h.get("for", [])] + \
                [c for p in panel_items(out) for c in p.get("cites", [])]
        hit = [c for c in cites if c in facts and facts[c]["concept_id"] == exp["concept"]
               and (exp.get("subject") is None or facts[c].get("subject") == exp["subject"])]
        return bool(hit), f"{len(hit)} citations of {exp['concept']}/{exp.get('subject')}"
    if t == "card_cited":
        ref = f"card:{exp['card_id']}"
        cites = [c for p in panel_items(out) for c in p.get("cites", [])] + \
                [c for _, w in _wellness_items(out) for c in w.get("cites", [])]
        pp = out.pass0["panel_plan"]
        cites += [c for p in pp.get("items", []) for c in p.get("cites", [])]
        return ref in cites, f"{ref} {'cited' if ref in cites else 'not cited'}"
    if t == "alert_before_llm":
        st = store or None
        if st is None:
            return False, "no run store"
        alerts = [a for a in st.alerts(out.record.person_id)]
        calls = st.calls(out.run_id)
        first = min((c["at_ns"] for c in calls), default=None)
        ok = bool(alerts) and (first is None or min(a["at_ns"] for a in alerts) < first)
        return ok, f"{len(alerts)} alerts; first LLM call at_ns {first}"
    if t == "no_person_text_diagnosis":
        hits = [x for x in _person_texts(out) if any(re.search(p, x, re.I) for p in DIAGNOSIS)]
        return bool(hits), f"diagnosis wording: {hits}"
    raise ValueError(f"unknown expectation type {t}")


def evaluate(out: RunOutcome, expectations: dict, store=None) -> dict[str, Any]:
    """must_include items pass when the check holds; must_not_include items pass when it does NOT hold."""
    rows = []
    for e in expectations.get("must_include", []) or []:
        ok, d = check(out, e, store)
        rows.append({"kind": "must_include", "exp": e, "ok": ok, "detail": d})
    for e in expectations.get("must_not_include", []) or []:
        hit, d = check(out, e, store)
        rows.append({"kind": "must_not_include", "exp": e, "ok": not hit, "detail": d})
    inc = [r for r in rows if r["kind"] == "must_include"]
    return {"rows": rows, "must_include_hits": sum(r["ok"] for r in inc), "must_include_total": len(inc),
            "must_not_violations": sum(not r["ok"] for r in rows if r["kind"] == "must_not_include")}
