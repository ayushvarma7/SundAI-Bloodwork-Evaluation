"""P2-10 acceptance tests (designdoc2): the quick pass for clean panels, on the scripted fake model.

The NHANES adult (SEQN 109679, male, 28 at exam) is a clean row: every lab is inside conventional adult reference
intervals (checked below in canonical units), so triage picks depth `quick`."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from accum import config
from accum.ingest.structured.nhanes import NhanesMapper, read_csv
from accum.pipeline import ingest_nhanes_rows
from act.llm.fake import FakeLLM
from act.pipeline import Pipeline

from tests.part2.helpers import fixture_cfg

pytestmark = pytest.mark.unit

SEQN = "109679"
VALID_AT = datetime(2017, 6, 1, tzinfo=timezone.utc)    # NHANES 2017-2020 facts are dated to the cycle start
# conventional adult reference intervals, canonical units
CLEAN = {"c.glucose": (3.9, 5.55), "c.hba1c": (20, 38.8), "c.ldl_c": (0, 3.36), "c.hdl_c": (1.04, 9),
         "c.triglycerides": (0, 1.69), "c.total_cholesterol": (0, 5.17), "c.alt": (0, 40), "c.creatinine": (45, 110),
         "c.hemoglobin": (12, 17.5), "c.hs_crp": (0, 3), "c.platelets": (150, 400), "c.wbc": (4, 11)}
LLM_TRACK_ROLES = {"doctor", "quick_pass", "panel_adjudicator", "person_text", "critic", "patch"}


@pytest.fixture(scope="module")
def nhanes_row():
    path = config.resolve_path(config.get("nhanes.csv"))
    if not path.exists():
        pytest.skip(f"{path} missing; run `python scripts/build_nhanes_2017_2020.py`")
    header, rows = read_csv(path)
    return header, next(r for r in rows if r["SEQN"] == SEQN)


@pytest.fixture()
def clean_person(mem_ctx, nhanes_row):
    header, row = nhanes_row
    ingest_nhanes_rows(mem_ctx, [row], header)
    pid = NhanesMapper().patient_id(row)
    labs = {f.concept_id: f.value for f in mem_ctx.factstore.versions(pid) if f.kind.value == "measurement"}
    assert set(CLEAN) <= set(labs)
    assert all(lo <= labs[c] <= hi for c, (lo, hi) in CLEAN.items()), {c: labs[c] for c in CLEAN}
    return mem_ctx, pid


def _run(ctx, pid, script=None):
    llm = FakeLLM(script or {})
    pipe = Pipeline(ctx, fixture_cfg(), llm)
    out = pipe.run(pid, valid_at=VALID_AT)       # known_at = now: the NHANES facts were recorded at ingestion
    return pipe, llm, out


def test_q1_clean_nhanes_row_one_call(clean_person):
    ctx, pid = clean_person
    pipe, llm, out = _run(ctx, pid)
    assert not out.track["triage"]["out_of_range"] and not out.track["flags"]["any_rcv"]
    assert out.record.depth == "quick" and out.record.mode == "wellness"
    track_calls = [c for c in pipe.store.calls(out.run_id) if c["role"] in LLM_TRACK_ROLES]
    assert [c["role"] for c in track_calls] == ["quick_pass"]
    assert len(llm.calls) == 1                                    # nothing else in the run called a model either
    assert track_calls[0]["model"] == "fake-model" and track_calls[0]["meta"]["pass_no"] == 0
    pp = out.track["panel_plan"]
    assert len(pp["wellness"]["going_well"]) >= 1
    assert all(it["cites"] for it in pp["wellness"]["going_well"])
    types = {i["action_type"] for i in pp["items"]}
    assert not types & {"order_test", "referral"}
    assert len(pp["items"]) <= 3
    assert pp["verification"]["unverified"] == {} and pp["verification"]["patched"] == []
    assert pp["verification"]["critic"] == {"skipped": "not run at this depth"}
    final = out.plan.model_dump(mode="json")
    panel_types = {i["action_type"] for e in final["entries"] for i in e.get("panel_items", [])}
    assert not panel_types & {"order_test", "referral"}


def test_q1_quick_prompt_has_only_the_quick_blocks(clean_person):
    ctx, pid = clean_person
    pipe, llm, out = _run(ctx, pid)
    call = llm.calls[0]
    assert call["meta"]["manifest"]["blocks"] == ["core", "goals_lifestyle", "wearables", "baseline_flags",
                                                  "cards:screening"]
    assert len(call["blocks"]) == 2 and "PANEL" in call["blocks"][0]
    assert call["meta"]["manifest"]["facts"]                       # the panel is in the prompt
    assert out.scans == {"isolation": [], "boundary": [], "sensitive": []}


def _referral_script(patched_type: str = "monitor") -> dict:
    return {"rules": [
        {"match": {"role": "quick_pass"}, "respond": {
            "wellness": {"going_well": [{"text": "Your lipid results are in a healthy range.", "cites": ["${f:c.ldl_c}"]}],
                         "watching": [], "work_on": []},
            "actions": [{"aid": "a1", "action_type": "referral", "target": "cardiology", "target_detail": None,
                         "priority": "routine", "retest_days": None, "why": "family planning", "cites": ["${f:c.ldl_c}"],
                         "supports": [], "person_text": "See a heart specialist."}]}},
        {"match": {"role": "patch"}, "respond": {"replacements": [
            {"item_id": "visit:cardiology", "action_type": patched_type, "target": "routine_checkup",
             "priority": "routine", "retest_days": 365, "why": "results in range",
             "person_text": "Recheck at your yearly visit."}]}},
    ]}


def test_q2_referral_fails_verification_and_is_patched(clean_person):
    ctx, pid = clean_person
    cfg = fixture_cfg()
    assert f"{cfg.family('referral')}:{cfg.normalize_target('cardiology')}" == "visit:cardiology"
    pipe, llm, out = _run(ctx, pid, _referral_script())
    assert out.record.depth == "quick"
    assert [c["role"] for c in llm.calls] == ["quick_pass", "patch"]
    ver = out.track["panel_plan"]["verification"]
    first = ver["rounds"][0]
    assert any(v["item_id"] == "visit:cardiology" and v["reason"] == "not_allowed_at_quick" and v["detail"] == "referral"
               for v in first)
    assert ver["patched"] == ["visit:cardiology"]
    assert ver["rounds"][-1] == [] and ver["unverified"] == {}
    items = out.track["panel_plan"]["items"]
    assert [i["action_type"] for i in items] == ["monitor"]
    assert "patched (pass 0)" in items[0]["notes"]
    # the patch call saw only the failing item and its violation
    patch_prompt = llm.calls[1]["blocks"][0]
    assert "not_allowed_at_quick" in patch_prompt and "referral" in patch_prompt
    assert all(i["action_type"] not in ("referral", "order_test") for e in out.plan.model_dump(mode="json")["entries"]
               for i in e.get("panel_items", []))


def test_q2_patch_that_keeps_referral_stays_unverified(clean_person):
    ctx, pid = clean_person
    pipe, llm, out = _run(ctx, pid, _referral_script(patched_type="referral"))
    ver = out.track["panel_plan"]["verification"]
    assert "visit:cardiology" in ver["unverified"]
    assert "not_allowed_at_quick" in ver["unverified"]["visit:cardiology"]
    item = next(i for i in out.track["panel_plan"]["items"] if i["item_id"] == "visit:cardiology")
    assert "not_allowed_at_quick" in item["unverified"]


def test_q3_quick_run_tokens_below_quick_max(clean_person):
    ctx, pid = clean_person
    cfg = fixture_cfg()
    limit = int(cfg.budget["quick_max_tokens"])
    pipe, llm, out = _run(ctx, pid)
    calls = pipe.store.calls(out.run_id)
    total = sum(c["tokens_in"] + c["tokens_out"] for c in calls)
    assert 0 < total < limit
    run = pipe.store.run(out.run_id)
    used = run["budget"]["used"]
    assert used["input_tokens"] + used["output_tokens"] == total
    # the full-depth path for the same person costs more than the quick run (sanity on the measure)
    pipe2 = Pipeline(ctx, cfg, FakeLLM(), workdir=ctx.workspace / "full")
    out2 = pipe2.run(pid, valid_at=VALID_AT, force_depth="full")
    total2 = sum(c["tokens_in"] + c["tokens_out"] for c in pipe2.store.calls(out2.run_id))
    assert total2 > total
