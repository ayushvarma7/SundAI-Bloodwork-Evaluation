"""P2-3 acceptance tests (designdoc2): world context library and context builder, W1-W6."""
from __future__ import annotations

import copy
import random
from datetime import datetime, timedelta, timezone

import pytest
import yaml

from act.config_loader import ConfigError, load_biovariation
from act.context.builder import select
from act.context.cards import load_cards

from tests.part2.helpers import add_facts, copy_config, draw, fixture_cfg, scenario_snapshot, snapshot

pytestmark = pytest.mark.unit

LYME = "env-lyme-northeast"


def _ids(keys) -> list[str]:
    return [k.split("@", 1)[0] for k in keys]


def _domains(cfg, keys) -> set[str]:
    return {cfg.cards[k]["domain"] for k in keys}


def _select(cfg, snap, cards=None):
    return select(cards if cards is not None else cfg.cards, list(snap.facts()), snap.valid_at,
                  concepts=snap.concepts, max_per_domain=int(cfg.cards_cfg.get("max_cards_per_domain", 3)))


# W1 ------------------------------------------------------------------------------------------------------------
def test_w1_syn001_selects_lyme_card(mem_ctx, p2cfg):
    _, snap = scenario_snapshot(mem_ctx, p2cfg, "SYN-001")
    assert LYME in _ids(snap.cards), snap.cards
    assert snap.card_payloads[next(k for k in snap.cards if k.startswith(LYME + "@"))]["domain"] == "environment"


def test_w1_syn002_selects_no_environment_card(mem_ctx, p2cfg):
    _, snap = scenario_snapshot(mem_ctx, p2cfg, "SYN-002")
    assert not any(f["concept_id"] in ("c.residence", "c.travel") for f in snap.facts())
    assert "environment" not in _domains(p2cfg, snap.cards), snap.cards


# W2 ------------------------------------------------------------------------------------------------------------
def test_w2_expired_card_never_selected_even_if_it_matches(mem_ctx, p2cfg):
    _, snap = scenario_snapshot(mem_ctx, p2cfg, "SYN-001")
    key = next(k for k in p2cfg.cards if k.startswith(LYME + "@"))
    assert key in _select(p2cfg, snap)  # control: it matches and is valid
    cards = copy.deepcopy(p2cfg.cards)
    cards[key]["expires_at"] = (snap.valid_at - timedelta(days=1)).date().isoformat()
    assert key not in _select(p2cfg, snap, cards)


def test_w2_expired_card_file_loads_but_is_not_selected(mem_ctx, tmp_path):
    """Expiry is checked at selection, not at load: an expired card file still loads, and is never selected."""
    cfg_dir = copy_config(tmp_path)
    path = cfg_dir / "cards" / "environment" / f"{LYME}.yaml"
    card = yaml.safe_load(path.read_text())
    card["valid_from"], card["expires_at"] = "2020-01-01", "2024-12-31"
    path.write_text(yaml.safe_dump(card, sort_keys=False))
    cfg = fixture_cfg(cfg_dir)
    assert any(k.startswith(LYME + "@") for k in cfg.cards)
    _, snap = scenario_snapshot(mem_ctx, cfg, "SYN-001")  # run_at 2025-06-15, after expiry
    assert LYME not in _ids(snap.cards)


# W3 ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("days_ago,expected", [(400, False), (300, True)])
def test_w3_within_days(mem_ctx, p2cfg, days_ago, expected):
    at = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
    trip = (at - timedelta(days=days_ago)).date().isoformat()
    person = f"P-W3-{days_ago}"
    add_facts(mem_ctx, person, [draw("w3", "2026-05-01", [
        {"concept": "c.travel", "value": {"destination": "CT"}, "valid_from": trip, "precision": "day"},
    ], doc_type="clinic_note")])
    snap = snapshot(mem_ctx, p2cfg, person, at)
    assert any(f["concept_id"] == "c.travel" for f in snap.facts())
    assert (LYME in _ids(snap.cards)) is expected, (days_ago, snap.cards)


# W4 ------------------------------------------------------------------------------------------------------------
def _write_card(cfg_dir, text: str):
    card = {
        "card_id": "env-test-lint", "version": 1, "type": "soft", "domain": "environment", "lenses": ["context"],
        "applies_when": {"any": [{"concept": "c.residence", "value_in": ["CT"]}]},
        "text": text, "effect": "test only", "source": "test fixture", "url": None, "evidence_grade": None,
        "valid_from": "2023-01-01", "expires_at": "2030-01-01",
    }
    p = cfg_dir / "cards" / "environment" / "env-test-lint.yaml"
    p.write_text(yaml.safe_dump(card, sort_keys=False))
    return p


def test_w4_control_short_clean_card_loads(tmp_path):
    cfg_dir = copy_config(tmp_path)
    _write_card(cfg_dir, "Ticks are common here in summer.")
    assert "env-test-lint@1" in fixture_cfg(cfg_dir).cards


def test_w4_card_over_60_words_fails_lint_at_load(tmp_path):
    cfg_dir = copy_config(tmp_path)
    _write_card(cfg_dir, " ".join(["word"] * 61))
    with pytest.raises(ConfigError, match="words"):
        fixture_cfg(cfg_dir)


def test_w4_card_with_banned_term_fails_lint_at_load(tmp_path):
    cfg_dir = copy_config(tmp_path)
    banned = next(ln.strip() for ln in (cfg_dir / "vocab" / "banned_phrases.txt").read_text().splitlines()
                  if ln.strip() and not ln.startswith("#") and not ln.lower().startswith("wellness:"))
    _write_card(cfg_dir, f"People here are often {banned} tick-borne disease.")
    with pytest.raises(ConfigError, match="banned or sensitive term"):
        fixture_cfg(cfg_dir)


def test_w4_card_with_sensitive_term_fails_lint_at_load(tmp_path):
    cfg_dir = copy_config(tmp_path)
    term = yaml.safe_load((cfg_dir / "sensitive_terms.yaml").read_text())["values"][0]
    p = _write_card(cfg_dir, f"Common among {term} residents.")
    with pytest.raises(ConfigError, match="banned or sensitive term"):
        load_cards([p], cfg_dir, banned_terms=[], sensitive_terms=[term])


# W5 ------------------------------------------------------------------------------------------------------------
def test_w5_selection_is_deterministic(mem_ctx, p2cfg):
    _, snap = scenario_snapshot(mem_ctx, p2cfg, "SYN-001")
    first = _select(p2cfg, snap)
    assert first == list(snap.cards)
    rng = random.Random(7)
    for _ in range(5):
        items = list(p2cfg.cards.items())
        rng.shuffle(items)
        facts = list(snap.facts())
        rng.shuffle(facts)
        again = select(dict(items), facts, snap.valid_at, concepts=snap.concepts,
                       max_per_domain=int(p2cfg.cards_cfg.get("max_cards_per_domain", 3)))
        assert again == first


# W6 ------------------------------------------------------------------------------------------------------------
def test_w6_biovariation_row_without_source_fails(tmp_path):
    cfg_dir = copy_config(tmp_path)
    p = cfg_dir / "biovariation.csv"
    assert load_biovariation(p)  # control: the shipped table loads and every row has a source
    assert all(r["source"] for r in load_biovariation(p).values())
    p.write_text(p.read_text().rstrip("\n") + "\nc.test_marker,5.0,2.0,\n")
    with pytest.raises(ConfigError, match="no source"):
        load_biovariation(p)
    with pytest.raises(ConfigError, match="no source"):
        fixture_cfg(cfg_dir)
