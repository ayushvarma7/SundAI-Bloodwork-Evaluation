"""P2-5 acceptance tests (designdoc2): baseline/RCV, triage, depth and seats, B1-B7."""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from act.config_loader import load_biovariation
from act.context.biovariation import rcv_percent
from act.llm_track import baseline as bl
from act.llm_track import seats

from tests.part2.helpers import add_facts, draw, run_triage, scenario_snapshot, snapshot

pytestmark = pytest.mark.unit

SRC_ACT = Path(__file__).resolve().parents[2] / "src" / "act"


def _fixture_bio(tmp_path, concept: str = "c.ferritin") -> dict:
    """A fixture biological-variation row: cv_i 5 %, cv_a 2 %."""
    p = tmp_path / "biovariation.csv"
    p.write_text(f"concept_id,cv_i,cv_a,source\n{concept},5.0,2.0,test fixture row (designdoc2 B1)\n")
    return load_biovariation(p)


def _series(concept: str, values: list[float]) -> list[dict]:
    t0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return [{"fact_id": f"f{i}", "concept_id": concept, "kind": "measurement", "assertion": "present",
             "subject": "patient", "value": v, "unit": "ug/L",
             "valid_from": (t0 + timedelta(days=90 * i)).isoformat().replace("+00:00", "Z")}
            for i, v in enumerate(values)]


# B1 ------------------------------------------------------------------------------------------------------------
def test_b1_rcv_value_and_pairwise_classification(tmp_path):
    bio = _fixture_bio(tmp_path, "c.test_marker")
    row = bio["c.test_marker"]
    rcv = rcv_percent(row["cv_i"], row["cv_a"], 1.96)
    assert round(rcv, 1) == 14.9
    near = bl.assess(_series("c.test_marker", [100, 110]), bio)["c.test_marker"]
    far = bl.assess(_series("c.test_marker", [100, 120]), bio)["c.test_marker"]
    assert near["status"] == "within_noise"
    assert far["status"] == "beyond_own_variation" and far["basis"] == "rcv_change"
    assert round(near["rcv_pct"], 1) == 14.9


# B2 ------------------------------------------------------------------------------------------------------------
def test_b2_ferritin_three_values_falling_8pct_each_is_rcv_trend(tmp_path):
    bio = _fixture_bio(tmp_path)
    vals = [100.0, 92.0, 92.0 * 0.92]
    # each step is within noise on its own
    for a, b in zip(vals, vals[1:]):
        assert bl.assess(_series("c.ferritin", [a, b]), bio)["c.ferritin"]["status"] == "within_noise"
    res = bl.assess(_series("c.ferritin", vals), bio)["c.ferritin"]
    assert res["status"] == "beyond_own_variation"
    assert res["basis"] == "rcv_trend"
    assert res["direction"] == "↓"
    assert res["fact_ids"] == ["f0", "f1", "f2"]
    assert abs(res["change_pct"]) > res["rcv_pct"]


def test_b2_two_points_are_not_a_trend(tmp_path):
    bio = _fixture_bio(tmp_path)
    res = bl.assess(_series("c.ferritin", [100.0, 92.0]), bio)["c.ferritin"]
    assert res["status"] == "within_noise"
    single = bl.assess(_series("c.ferritin", [100.0]), bio)["c.ferritin"]
    assert single["status"] == "insufficient_history"


# B3 ------------------------------------------------------------------------------------------------------------
def test_b3_syn006_healthy_drift_is_wellness_small_with_coach(mem_ctx, p2cfg):
    _, snap = scenario_snapshot(mem_ctx, p2cfg, "SYN-006")
    tr, base, _ = run_triage(p2cfg, snap)
    assert not tr.flags["any_out_of_range"]
    beyond = {c for c, b in base.items() if b["status"] == "beyond_own_variation"}
    assert beyond == {"c.ferritin"}, base
    assert base["c.ferritin"]["basis"] == "rcv_trend" and base["c.ferritin"]["direction"] == "↓"
    assert tr.mode == "wellness"
    assert tr.depth == "small"
    filled = seats.fill(p2cfg.seats, tr.depth, tr.mode, tr.flags)
    assert filled.get(3) == "coach"
    assert "zebra_hunter" not in filled.values()


# B4 ------------------------------------------------------------------------------------------------------------
def test_b4_syn003_unexplained_cluster_full_with_zebra(mem_ctx, p2cfg):
    _, snap = scenario_snapshot(mem_ctx, p2cfg, "SYN-003")
    tr, _, rare = run_triage(p2cfg, snap)
    assert rare, "the rare matcher found no candidate"
    top = rare[0]["score"]
    print(f"\nSYN-003 top rare-matcher score (Jaccard): {top}; "
          f"min_rare_score = {p2cfg.triage['signals']['unexplained_cluster']['min_rare_score']}")
    assert tr.flags["unexplained_cluster"]
    assert tr.depth == "full"
    filled = seats.fill(p2cfg.seats, tr.depth, tr.mode, tr.flags)
    assert filled.get(3) == "zebra_hunter"


# B5 ------------------------------------------------------------------------------------------------------------
def test_b5_clean_nhanes_row_is_quick(mem_ctx, p2cfg):
    from accum.pipeline import ingest_nhanes_rows
    from tests.nhanes_helpers import load_sample

    header, rows = load_sample(10)
    ingest_nhanes_rows(mem_ctx, rows, header)
    at = datetime.now(timezone.utc)
    checked = 0
    for pid in sorted(mem_ctx.factstore.patients()):
        snap = snapshot(mem_ctx, p2cfg, pid, at)
        if not any(f.get("kind") == "measurement" for f in snap.facts()):
            continue
        tr, _, _ = run_triage(p2cfg, snap)
        if tr.flags["any_out_of_range"] or tr.flags["new_symptoms"] or tr.flags["any_rcv"]:
            continue  # not a clean row
        assert tr.depth == "quick", (pid, tr.flags)
        seats_ = seats.fill(p2cfg.seats, tr.depth, tr.mode, tr.flags)
        assert seats_ == {}
        checked += 1
    assert checked >= 1, "no clean NHANES row in the sample"


# B6 ------------------------------------------------------------------------------------------------------------
def _imports(path: Path, source: str | None = None) -> set[str]:
    tree = ast.parse(source if source is not None else path.read_text(), filename=str(path))
    pkg = ".".join(path.relative_to(SRC_ACT.parent).with_suffix("").parts[:-1])
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg.split(".")
                base = base[: len(base) - (node.level - 1)]
                mod = ".".join(base + ([node.module] if node.module else []))
            else:
                mod = node.module or ""
            out.add(mod)
            out |= {f"{mod}.{a.name}" for a in node.names}
    return out


def _hits(files: list[Path], forbidden: str) -> list[str]:
    return [f"{p.relative_to(SRC_ACT)}: {m}" for p in files for m in sorted(_imports(p))
            if m == forbidden or m.startswith(forbidden + ".")]


def test_b6_llm_track_never_imports_rules_adapter():
    files = sorted((SRC_ACT / "llm_track").rglob("*.py"))
    assert files and SRC_ACT.joinpath("llm_track", "prompts.py") in files
    reask = SRC_ACT / "final_loop" / "reask.py"
    if reask.exists():
        files.append(reask)
    assert _hits(files, "act.rules_adapter") == []


def test_b6_rules_adapter_never_imports_llm_track():
    files = sorted((SRC_ACT / "rules_adapter").rglob("*.py"))
    assert files
    assert _hits(files, "act.llm_track") == []


def test_b6_import_scanner_catches_a_violation():
    """The scanner itself works: planted absolute and relative imports are both caught (nothing is written)."""
    probe = SRC_ACT / "llm_track" / "probe.py"
    for src in ("from act.rules_adapter import evaluator\n", "import act.rules_adapter.variables\n",
                "from ..rules_adapter import evaluator\n", "from ..rules_adapter.variables import build\n"):
        mods = _imports(probe, src)
        assert any(m == "act.rules_adapter" or m.startswith("act.rules_adapter.") for m in mods), (src, mods)


# B7 ------------------------------------------------------------------------------------------------------------
def _alt(value: float, day: str) -> dict:
    return {"concept": "c.alt", "value": value, "unit": "U/L", "reference_range": "7-56 U/L",
            "valid_from": day, "precision": "day"}


def test_b7_single_out_of_range_value_is_not_confirmed(mem_ctx, p2cfg):
    at = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
    add_facts(mem_ctx, "P-B7", [draw("b7", "2026-05-20", [_alt(72, "2026-05-20")])])
    tr, _, _ = run_triage(p2cfg, snapshot(mem_ctx, p2cfg, "P-B7", at))
    assert tr.flags["any_out_of_range"]
    assert not tr.flags["confirmed_abnormal"]


def test_b7_control_two_out_of_range_values_are_confirmed(mem_ctx, p2cfg):
    at = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
    add_facts(mem_ctx, "P-B7b", [draw("b7a", "2026-03-01", [_alt(70, "2026-03-01")]),
                                 draw("b7b", "2026-05-20", [_alt(72, "2026-05-20")])])
    tr, _, _ = run_triage(p2cfg, snapshot(mem_ctx, p2cfg, "P-B7b", at))
    assert tr.flags["confirmed_abnormal"]
