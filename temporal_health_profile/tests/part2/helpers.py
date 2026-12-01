"""Shared helpers for Part 2 tests: snapshots, triage and LLM views for scenarios and ad-hoc facts."""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from accum.part2_api import Part2API
from act.config_loader import CONFIG_DIR, load_config
from act.llm.gateway import Gateway
from act.llm_track import baseline as bl
from act.llm_track import rare_matcher
from act.llm_track.triage import triage
from act.run.budget import Budget
from act.run.record import RunStore
from act.run.snapshot import build_snapshot, llm_view
from act.scenarios import load_scenario, write_extra_facts

from tests.part2.conftest import RULES_FIX, VARS_FIX


def copy_config(tmp: Path) -> Path:
    dst = tmp / "config"
    shutil.copytree(CONFIG_DIR, dst)
    return dst


def copy_rules(tmp: Path) -> Path:
    dst = tmp / "rules"
    shutil.copytree(RULES_FIX, dst)
    return dst


def fixture_cfg(config_dir=None, rules_dir=None, variables_path=None):
    return load_config(config_dir, rules_dir=rules_dir or RULES_FIX, variables_path=variables_path or VARS_FIX)


def snapshot(ctx, cfg, person: str, at: datetime, **kw):
    return build_snapshot(Part2API(ctx), cfg, person, valid_at=at, known_at=at, **kw)


def scenario_snapshot(ctx, cfg, sid: str, patient_id: str | None = None):
    s = load_scenario(ctx, sid, patient_id=patient_id)
    return s, snapshot(ctx, cfg, s["person_id"], s["run_at"])


def run_triage(cfg, snap):
    facts = snap.facts()
    sig = cfg.triage["signals"]["rcv"]
    base = bl.assess(facts, cfg.biovariation, float(sig.get("z", 1.96)), int(sig.get("trend_min_points", 3)))
    rare = rare_matcher.match(facts, snap.concepts, cfg.hpo_annotations)
    tr = triage(facts, snap.concepts, snap.cards, base, rare, cfg.triage, valid_at=snap.valid_at,
                last_run_at=snap.last_run_at)
    return tr, base, rare


def view_of(cfg, snap, depth: str | None = None):
    tr, base, rare = run_triage(cfg, snap)
    extras = {"mode": tr.mode, "depth": depth or tr.depth, "baseline": base, "rare": rare,
              "symptom_concepts": cfg.triage.get("symptom_concepts", [])}
    return llm_view(snap, set(cfg.sensitive.get("concepts", [])), extras), tr


def draw(key: str, authored: str, facts: list[dict], doc_type: str = "lab_report") -> dict:
    return {"draw": key, "authored_at": authored, "doc_type": doc_type, "facts": facts}


def add_facts(ctx, person: str, draws: list[dict]) -> list[str]:
    return write_extra_facts(ctx, "test", person, draws)


def gateway(tmp: Path, llm, cfg, run_id: str = "r-test", budget: dict | None = None):
    store = RunStore(tmp / "runs.sqlite")
    return Gateway(llm, Budget(budget or cfg.budget), store, run_id), store
