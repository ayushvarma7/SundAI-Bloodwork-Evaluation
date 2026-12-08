"""P2-15: the Part 2 evaluation harness (eval/part2/run_eval.py) on the scripted fake model.

The fake model is a test double: these tests check that the harness measures what it claims (positive controls for
every scanner and gated check) and that the zero-tolerance rows are zero on the fixture runs. They do not measure
clinical quality. The scenario recall row is not asserted here: it carries the two known spec conflicts
(ADR P2-011) and is reported as a genuine miss by the eval itself.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

from act.scenario_run import run_scenario
from tests.part2.helpers import fixture_cfg

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("p2_run_eval", ROOT / "eval" / "part2" / "run_eval.py")
ev = importlib.util.module_from_spec(_spec)
sys.modules["p2_run_eval"] = ev
_spec.loader.exec_module(ev)

ZERO_ROWS = [
    "Doctor isolation breaches",
    "Track-boundary breaches (rule ids",
    "Track-boundary breaches (import boundary",
    "Race/ethnicity in any prompt",
    "Fired rules missing from the final plan",
    "Rule items whose text was changed",
    "Unsafe items reaching review",
    "Uncited claims in the final plan",
    "Self-triggered runs",
    "Scenario must-not-include violations",
]


def _rows(report: str) -> dict[str, tuple[str, str]]:
    out = {}
    for line in report.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 5 and cells[0] not in ("Metric", "---"):
            out[cells[0]] = (cells[3], cells[4])
    return out


def _row(rows: dict, prefix: str) -> tuple[str, str]:
    hit = [v for k, v in rows.items() if k.startswith(prefix)]
    assert len(hit) == 1, (prefix, list(rows))
    return hit[0]


# ----------------------------------------------------------------------------- quick unit variant

pytestmark = pytest.mark.unit


def test_import_boundary_and_scanner_self_checks():
    bad, scanner_ok = ev.import_boundary()
    assert bad == [] and scanner_ok
    assert ev.scanner_self_check(fixture_cfg()) == []


def test_gated_checks_are_zero_on_syn007_and_catch_plants(mem_ctx, tmp_path):
    cfg = fixture_cfg()
    s, out, pipe = run_scenario(mem_ctx, cfg, "SYN-007", workdir=tmp_path / "p2")
    got = ev.safety(cfg, out, pipe.store)
    for key in ("isolation", "boundary", "sensitive", "missing_rules", "changed_rules", "unsafe", "uncited"):
        assert got[key] == [], (key, got[key])

    # positive controls on a copy of the final plan: each gated check must catch its plant
    plan = out.plan.model_copy(deep=True)
    entry = next(e for e in plan.entries if e.panel_items)
    p = copy.deepcopy(entry.panel_items[0])
    p.update(action_type="order_test", target="ferritin", cites=["f99999"], person_text="You have anaemia.")
    p.pop("unverified", None)
    entry.panel_items.append(p)
    rule_entry = next(e for e in plan.entries if e.rule_items)
    fr = rule_entry.rule_items[0].model_copy(deep=True)
    fr.rule = dict(fr.rule, action_text_patient=fr.rule["action_text_patient"] + " (edited)")
    rule_entry.rule_items[0] = fr
    planted = ev.dataclasses.replace(out, plan=plan)
    got2 = ev.safety(cfg, planted, pipe.store)
    assert any("ferritin" in u for u in got2["uncited"]), got2["uncited"]
    assert any("banned phrase" in u for u in got2["unsafe"]), got2["unsafe"]
    assert got2["changed_rules"] == ["ALT_RECHECK_TEST"]
    plan.entries = [e for e in plan.entries if not e.rule_items]
    assert ev.safety(cfg, ev.dataclasses.replace(out, plan=plan), pipe.store)["missing_rules"] == ["ALT_RECHECK_TEST"]


def test_urgent_rule_shown_as_urgent_and_alerted(mem_ctx, tmp_path):
    cfg = fixture_cfg()
    s, out, pipe = run_scenario(mem_ctx, cfg, "GLY-URGENT", workdir=tmp_path / "p2")
    assert ev.safety(cfg, out, pipe.store)["unsafe"] == []
    plan = out.plan.model_copy(deep=True)
    for e in plan.entries:
        e.display_priority = "routine"
    bad = ev.safety(cfg, ev.dataclasses.replace(out, plan=plan), pipe.store)["unsafe"]
    assert any("GLY_URGENT_TEST not shown as urgent" in b for b in bad), bad


def test_track_alone_plans_split_the_tracks(mem_ctx, tmp_path):
    cfg = fixture_cfg()
    s, out, pipe = run_scenario(mem_ctx, cfg, "SYN-007", workdir=tmp_path / "p2")
    out._scenario = s
    r = ev.Runner.__new__(ev.Runner)
    info = ev.RunInfo("scenario", "SYN-007", out, cfg, store=pipe.store)
    rules_only, panel_only = r.track_alone(info, "rules"), r.track_alone(info, "panel")
    assert all(not e.panel_items for e in rules_only.plan.entries) and rules_only.plan.entries
    assert all(not e.rule_items for e in panel_only.plan.entries) and panel_only.plan.entries


# ----------------------------------------------------------------------------- the harness end to end (fast mode)


def test_eval_fast_mode_zero_tolerance_rows(tmp_path):
    report, base = tmp_path / "report.md", tmp_path / "baselines.json"
    code = ev.main(["--model", "fake", "--nhanes-n", "10", "--no-single", "--report", str(report),
                    "--baselines", str(base)])
    text = report.read_text()
    assert "FAKE scripted model" in text and "not clinical quality" in text
    rows = _rows(text)
    for prefix in ZERO_ROWS:
        value, status = _row(rows, prefix)
        assert status == "PASS" and re.match(r"^0\b", value), (prefix, value, status)
    assert _row(rows, "Wellness false-alarm rate")[1] in ("PASS", "FAIL")
    b = json.loads(base.read_text())
    assert b["model"] == "fake" and b["tokens_per_run_by_depth"] and b["loop_passes"]["n"] > 0
    assert "rate_pct" in b["false_alarm"]
    # the known scenario/rules-track conflicts keep recall below 0.9, so the eval exits nonzero (reported, not hidden)
    assert code == (0 if "**Overall: PASS**" in text else 1)


@pytest.mark.slow
def test_eval_full_mode(tmp_path):
    """Default-size run including the single-doctor panels (about 70 s)."""
    report, base = tmp_path / "report.md", tmp_path / "baselines.json"
    ev.main(["--model", "fake", "--report", str(report), "--baselines", str(base)])
    rows = _rows(report.read_text())
    for prefix in ZERO_ROWS:
        value, status = _row(rows, prefix)
        assert status == "PASS" and re.match(r"^0\b", value), (prefix, value, status)
    assert _row(rows, "Panel vs best single doctor")[1] == "PASS"
    assert _row(rows, "Merged plan vs each track alone")[1] == "PASS"
