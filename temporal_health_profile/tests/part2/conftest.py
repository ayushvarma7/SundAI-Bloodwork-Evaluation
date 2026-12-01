"""Part 2 test fixtures and X4 helpers.

X4: protected rules-track paths are hashed at session start and compared at the end. The session hooks that do
this live in tests/conftest.py (pytest only calls pytest_sessionstart on conftests loaded before the session
starts, which a nested conftest is not); they call x4_start / x4_finish below and fill _START here.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from act.config_loader import load_binding, CONFIG_DIR

P2_FIX = Path(__file__).resolve().parents[1] / "fixtures" / "part2"
RULES_FIX = P2_FIX / "rules"
VARS_FIX = P2_FIX / "variables.yaml"


def tree_hash(paths: list[Path]) -> dict[str, str]:
    out = {}
    for root in paths:
        if not root.exists():
            continue
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
        for p in files:
            out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


_START: dict[str, str] = {}


def protected_paths() -> list[Path]:
    return load_binding(CONFIG_DIR).protected_paths


def x4_start() -> None:
    _START.clear()
    _START.update(tree_hash(protected_paths()))


def x4_finish(session) -> None:
    if not _START:
        return
    now = tree_hash(protected_paths())
    if now != _START:
        changed = sorted(set(now.items()) ^ set(_START.items()))
        print(f"\nX4 FAILED: files under protected rules-track paths changed during the test session: {changed[:5]}")
        session.exitstatus = 1


@pytest.fixture(scope="session")
def protected_start() -> dict[str, str]:
    return dict(_START)


@pytest.fixture()
def p2cfg():
    from act.config_loader import load_config

    return load_config(rules_dir=RULES_FIX, variables_path=VARS_FIX)
