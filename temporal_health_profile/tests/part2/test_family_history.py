"""VibeCoded PR-012 (ADR P2-011, SYN-002): a first-degree family history keeps a case off the quick pass; world-card
matching knows whose fact it is; the USPSTF BRCA card applies on a relative's breast or ovarian cancer."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from act.context.matcher import evaluate
from act.llm_track.prompts import render_lens
from act.llm_track.triage import triage

from tests.part2.helpers import fixture_cfg, run_triage, scenario_snapshot, view_of

pytestmark = pytest.mark.unit

AT = datetime(2025, 3, 4, 12, tzinfo=timezone.utc)
BRCA = "screen-uspstf-brca"


@pytest.fixture(scope="module")
def cfg():
    return fixture_cfg()


def _fact(fid, concept, *, subject="patient", relation=None, assertion="present", value=None, kind="state", **kw):
    f = {"fact_id": fid, "concept_id": concept, "kind": kind, "assertion": assertion, "subject": subject,
         "relation": relation, "value": value, "valid_from": "2025-03-03T00:00:00Z",
         "recorded_at": "2025-03-03T17:00:00Z"}
    f.update(kw)
    return f


def _clean_lab(fid="lab1", subject="patient", relation=None, value=5.2):
    return _fact(fid, "c.hba1c", subject=subject, relation=relation, kind="measurement", value=value, unit="%",
                 original_value=str(value), original_unit="%", reference_range="4.0-5.6 %")


def _mother(value="breast cancer", assertion="present", relation="mother", kind="state"):
    return _fact("fam1", "c.condition", subject="family_member", relation=relation, assertion=assertion,
                 value={"name": value}, kind=kind)


def _triage(cfg, facts):
    return triage(facts, {}, [], {}, [], cfg.triage, valid_at=AT)


# ------------------------------------------------------------------------------------------------------ triage


def test_first_degree_family_history_keeps_a_clean_case_off_the_quick_pass(cfg):
    tr = _triage(cfg, [_clean_lab(), _mother()])
    assert tr.flags["family_history"] is True
    assert tr.depth == "small" and tr.mode == "wellness"
    assert not tr.flags["any_out_of_range"] and not tr.flags["new_symptoms"]


@pytest.mark.parametrize("fam, why", [
    (None, "no family history"),
    (_mother(relation="maternal aunt"), "second-degree relative only"),
    (_mother(assertion="absent"), "relative's condition recorded as absent"),
    (_mother(kind="hypothesis"), "inferred, not evidence"),
])
def test_other_cases_stay_on_the_quick_pass(cfg, fam, why):
    tr = _triage(cfg, [_clean_lab()] + ([fam] if fam else []))
    assert tr.flags["family_history"] is False, why
    assert tr.depth == "quick", why


def test_a_relatives_data_never_fires_the_persons_own_signals(cfg):
    sister_lab = _clean_lab("lab2", subject="family_member", relation="sister", value=9.8)    # out of range
    sister_sym = _fact("s1", "c.chest_pain", subject="family_member", relation="sister")
    tr = _triage(cfg, [_clean_lab(), sister_lab, sister_sym])
    assert tr.flags["family_history"] is True               # a first-degree relative with a present fact
    assert not tr.flags["any_out_of_range"] and not tr.flags["new_symptoms"] and not tr.flags["confirmed_abnormal"]
    assert tr.out_of_range == {} and tr.symptoms == []


# ------------------------------------------------------------------------------------------------------ matcher


def test_a_leaf_matches_only_the_persons_own_facts_by_default():
    leaf = {"concept": "c.condition", "value_in": ["breast cancer"]}
    assert evaluate(leaf, [_mother()], AT)[0] is False                     # the mother's cancer is not hers
    own = _fact("p1", "c.condition", value={"name": "breast cancer"})
    assert evaluate(leaf, [own], AT)[0] is True


def test_subject_family_member_and_relation_in():
    fam = {"concept": "c.condition", "subject": "family_member", "value_contains": ["breast cancer"]}
    assert evaluate(fam, [_mother()], AT)[0] is True
    assert evaluate(fam, [_fact("p1", "c.condition", value={"name": "breast cancer"})], AT)[0] is False
    narrow = {**fam, "relation_in": ["Sister"]}
    assert evaluate(narrow, [_mother()], AT)[0] is False
    assert evaluate(narrow, [_mother(relation="sister")], AT)[0] is True


@pytest.mark.parametrize("text, ok", [("Breast cancer at 45", True), ("invasive breast carcinoma", False),
                                      ("ovarian cyst", False)])
def test_value_contains_is_case_insensitive_substring(text, ok):
    leaf = {"concept": "c.condition", "subject": "family_member", "value_contains": ["breast cancer"]}
    assert evaluate(leaf, [_mother(value=text)], AT)[0] is ok


def test_phenotype_count_and_age_use_the_persons_own_facts():
    concepts = {"c.rash": {"ontology": {"hpo": "HP:0000988"}}, "c.joint_pain": {"ontology": {"hpo": "HP:0002829"}}}
    rel = [_fact("r1", "c.rash", subject="family_member", relation="mother"),
           _fact("r2", "c.joint_pain", subject="family_member", relation="mother")]
    assert evaluate({"phenotype_count_at_least": 1}, rel, AT, concepts)[0] is False
    dob_mother = _fact("d1", "c.date_of_birth", subject="family_member", relation="mother", value="1950-01-01")
    assert evaluate({"concept": "c.age", "op": ">=", "value": 70}, [dob_mother], AT)[0] is False


# ------------------------------------------------------------------------------------------------------ card


def test_brca_card_loads_without_ancestry_wording(cfg):
    [card] = [c for k, c in cfg.cards.items() if k.startswith(BRCA + "@")]
    assert card["domain"] == "screening" and card["evidence_grade"] == "B"
    assert set(card["lenses"]) == {"generalist_prevention", "prevention_specialist"}
    for word in ("ancestry", "ashkenazi", "jewish", "ethnic", "race"):
        assert word not in card["text"].lower()


def test_brca_card_applies_on_a_relatives_cancer_not_the_persons_own(cfg):
    [card] = [c for k, c in cfg.cards.items() if k.startswith(BRCA + "@")]
    when = card["applies_when"]
    assert evaluate(when, [_mother()], AT)[0] is True
    assert evaluate(when, [_mother(value="ovarian cancer", relation="maternal aunt")], AT)[0] is True
    assert evaluate(when, [_fact("p1", "c.condition", value={"name": "breast cancer"})], AT)[0] is False
    male = _fact("sx", "c.sex", value="male")
    assert evaluate(when, [_mother(), male], AT)[0] is False
    assert evaluate(when, [_mother(value="colon cancer")], AT)[0] is False


def test_syn002_end_to_end_panel_sees_family_history_and_the_card(mem_ctx, cfg):
    s, snap = scenario_snapshot(mem_ctx, cfg, "SYN-002")
    assert [k.split("@")[0] for k in snap.cards] == [BRCA]
    tr, _, _ = run_triage(cfg, snap)
    assert tr.flags["family_history"] and tr.depth == "small"
    view, _ = view_of(cfg, snap)
    gp = cfg.doctors["generalist_prevention"]
    texts, _lines = render_lens(view, gp, list(gp.lens))
    prompt = "\n".join(texts)
    assert "mother: " in prompt and "breast cancer" in prompt.lower()
    assert BRCA in prompt
    coach = cfg.doctors["coach"]
    ctexts, _ = render_lens(view, coach, list(coach.lens))
    assert BRCA not in "\n".join(ctexts)
