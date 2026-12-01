"""P2-7 acceptance tests (designdoc2): the doctor runner, isolated and in parallel. D1-D4 on the scripted fake
model (and a mocked Anthropic client for the wire format); D5 on the real model through the record/replay cache."""
from __future__ import annotations

import json
import re
import threading
from types import SimpleNamespace

import pytest

from act.llm.client import LLMRequest, RealLLM
from act.llm.fake import FakeLLM
from act.llm_track import seats
from act.llm_track.doctors import run_doctors, run_one
from act.pipeline import Pipeline
from act.run.scans import SUBSTR, isolation_breaches, prompt_text
from act.scenarios import load_scenario

from tests.conftest import skip_if_no_llm
from tests.part2.helpers import fixture_cfg, gateway, scenario_snapshot, view_of

SEATED = {"generalist", "prevention_specialist", "zebra_hunter", "context", "steward"}


def _run(ctx, script=None, llm=None):
    s = load_scenario(ctx, "SYN-003")
    llm = llm or FakeLLM(script or {})
    pipe = Pipeline(ctx, fixture_cfg(), llm)
    out = pipe.run(s["person_id"], valid_at=s["run_at"], known_at=s["run_at"])
    return pipe, llm, out


def _doctor_calls(calls: list[dict]) -> list[dict]:
    return [c for c in calls if c["role"] == "doctor"]


def _seated(cfg, view, tr):
    ids = seats.fill(cfg.seats, view.extras["depth"], tr.mode, tr.flags)
    return {s: cfg.doctors[d] for s, d in ids.items()}


# ----------------------------------------------------------------------------- D1


@pytest.mark.unit
def test_d1_five_seated_doctors_five_calls_fresh_message_lists(mem_ctx):
    pipe, llm, out = _run(mem_ctx)
    assert out.record.depth == "full"
    docs = _doctor_calls(llm.calls)
    assert len(docs) == 5
    assert {c["doctor_id"] for c in docs} == SEATED
    for c in docs:
        # one system message (a string) and one user message made of content blocks
        assert isinstance(c["system"], str) and c["system"].strip()
        assert isinstance(c["blocks"], list) and len(c["blocks"]) == 3
        assert all(isinstance(b, str) and b for b in c["blocks"])
        assert c["meta"]["pass_no"] == 0 and not c["meta"].get("repair")
    # every seat produced a draft, and the run store holds the same five doctor calls
    assert set(out.track["drafts"]) == SEATED
    assert len(_doctor_calls(pipe.store.calls(out.run_id))) == 5


class _MockAnthropic:
    """Captures messages.create kwargs; answers each doctor with a minimal valid draft echoing the prompt nonce."""

    def __init__(self):
        self.calls: list[dict] = []
        self._lock = threading.Lock()
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kw):
        with self._lock:
            self.calls.append(kw)
        text = "\n".join(b["text"] for b in kw["messages"][0]["content"])
        nonce = re.search(r"draft_nonce: (\S+)", text).group(1)
        draft = {"draft_nonce": nonce, "doctor_id": "x", "hypotheses": [], "actions": [], "needs": [],
                 "blind_spots": [], "wellness": None}
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(draft))],
                               usage=SimpleNamespace(input_tokens=100, output_tokens=20, cache_read_input_tokens=0,
                                                     cache_creation_input_tokens=0))


@pytest.mark.unit
def test_d1_wire_format_one_system_one_user_message(mem_ctx, tmp_path):
    """Through the real client (Anthropic SDK mocked): each doctor call is a new message list with exactly one
    system prompt and exactly one user message whose content is the prompt's blocks."""
    cfg = fixture_cfg()
    _, snap = scenario_snapshot(mem_ctx, cfg, "SYN-003")
    view, tr = view_of(cfg, snap)
    assert view.extras["depth"] == "full"
    mock = _MockAnthropic()
    llm = RealLLM(cfg.models, mode="off", client_factory=lambda: mock, cache_dir=str(tmp_path / "cache"))
    gw, store = gateway(tmp_path, llm, cfg)
    results = run_doctors(_seated(cfg, view, tr), view, gw, cfg)
    assert len(results) == 5 and all(r.status == "ok" for r in results)
    assert len(mock.calls) == 5 and llm.network_calls == 5
    for kw, r in zip(sorted(mock.calls, key=lambda k: k["messages"][0]["content"][2]["text"]),
                     sorted(results, key=lambda r: r.prompt.blocks[2])):
        assert len(kw["system"]) == 1 and kw["system"][0]["text"] == r.prompt.system
        assert len(kw["messages"]) == 1 and kw["messages"][0]["role"] == "user"
        content = kw["messages"][0]["content"]
        assert [b["text"] for b in content] == r.prompt.blocks
        assert all(b["type"] == "text" for b in content)
    # no message list object is shared between calls
    assert len({id(kw["messages"]) for kw in mock.calls}) == 5


# ----------------------------------------------------------------------------- D2

_PROSE = {d: f"{d.upper()} canary paragraph number {i}: this distinctive draft prose must never reach another doctor"
          for i, d in enumerate(sorted(SEATED))}


def _canary_script() -> dict:
    rules = []
    for d, prose in _PROSE.items():
        rules.append({"match": {"role": "doctor", "doctor_id": d}, "respond": {
            "draft_nonce": "${nonce}", "doctor_id": "${doctor_id}", "hypotheses": [], "needs": [], "wellness": None,
            "actions": [{"aid": "a1", "action_type": "monitor", "target": f"canary_target_{d}", "target_detail": None,
                         "priority": "routine", "retest_days": 365, "why": "canary prose " + d, "cites": [],
                         "supports": []}],
            "blind_spots": [prose]}})
    return {"rules": rules}


@pytest.mark.unit
def test_d2_isolation_canary(mem_ctx):
    pipe, llm, out = _run(mem_ctx, _canary_script())
    calls = pipe.store.calls(out.run_id)
    assert isolation_breaches(calls) == []
    docs = _doctor_calls(calls)
    assert len(docs) == 5
    nonces = {c["doctor_id"]: c["meta"]["nonce"] for c in docs}
    assert len(set(nonces.values())) == 5
    drafts = {c["doctor_id"]: c["response"] for c in docs}
    assert all(_PROSE[d] in drafts[d] for d in SEATED)            # the canary prose really is in each draft
    for c in docs:
        me = c["doctor_id"]
        text = " ".join(prompt_text(c).split())
        assert nonces[me] in text                                 # its own nonce is there
        for other in SEATED - {me}:
            assert nonces[other] not in text, f"{me}'s prompt contains {other}'s nonce"
            resp = " ".join(drafts[other].split())
            hits = [resp[i:i + SUBSTR] for i in range(0, len(resp) - SUBSTR + 1) if resp[i:i + SUBSTR] in text]
            # shared JSON scaffolding can coincide; the other doctor's own prose never may
            assert not any(_PROSE[other][:SUBSTR] in h or h in _PROSE[other] for h in hits), \
                f"{me}'s prompt contains a 40-char substring of {other}'s draft"


@pytest.mark.unit
def test_d2_scan_catches_a_planted_leak(mem_ctx):
    """Negative control: the scan is not vacuous."""
    pipe, llm, out = _run(mem_ctx, _canary_script())
    calls = pipe.store.calls(out.run_id)
    docs = _doctor_calls(calls)
    a, b = docs[0], docs[1]
    leaked_nonce = [dict(c) for c in calls]
    i = leaked_nonce.index(next(c for c in leaked_nonce if c["call_id"] == a["call_id"]))
    leaked_nonce[i] = {**a, "blocks": a["blocks"] + [f"note: {b['meta']['nonce']}"]}
    assert any(x["breach"] == f"nonce of {b['doctor_id']}" for x in isolation_breaches(leaked_nonce))
    leaked_text = [dict(c) for c in calls]
    leaked_text[i] = {**a, "blocks": a["blocks"] + [_PROSE[b["doctor_id"]]]}
    assert any(x["breach"] == f"substring of {b['doctor_id']} output" for x in isolation_breaches(leaked_text))


# ----------------------------------------------------------------------------- D3


@pytest.mark.unit
def test_d3_invalid_json_one_repair_then_abstain(mem_ctx):
    script = {"rules": [{"match": {"role": "doctor", "doctor_id": "steward"}, "behavior": "invalid_json", "times": 2}]}
    pipe, llm, out = _run(mem_ctx, script)
    steward = [c for c in _doctor_calls(llm.calls) if c["doctor_id"] == "steward"]
    assert len(steward) == 2, "exactly one repair call"
    first, repair = steward
    assert not first["meta"].get("repair") and repair["meta"]["repair"]
    # the repair holds only steward's own prompt, its own invalid output and the errors
    assert repair["system"] == first["system"]
    assert repair["blocks"][:3] == first["blocks"] and len(repair["blocks"]) == 4
    extra = repair["blocks"][3]
    assert extra.startswith("Your previous output did not validate.")
    assert first["response"] in extra and "Validation errors:" in extra and "not valid JSON" in extra
    assert repair["meta"]["nonce"] == first["meta"]["nonce"]
    others = {c["meta"]["nonce"] for c in _doctor_calls(llm.calls) if c["doctor_id"] != "steward"}
    others_resp = [c["response"] for c in _doctor_calls(llm.calls) if c["doctor_id"] != "steward"]
    text = prompt_text(repair)
    assert not any(n in text for n in others)
    assert not any(r in text for r in others_resp)
    # second failure: the seat abstains and the run continues
    seats_ = out.track["panel_plan"]["seats"]
    assert seats_["steward"] == "abstained"
    assert all(seats_[d] == "ok" for d in SEATED - {"steward"})
    assert "steward" not in out.track["drafts"]
    rec = pipe.store.run(out.run_id)
    assert rec["final_plan_id"] and rec["status"] in ("awaiting_review", "delivered")
    assert any(c["role"] != "doctor" for c in llm.calls)          # post-doctor steps still ran


@pytest.mark.unit
def test_d3_repair_succeeds_seat_ok(mem_ctx):
    script = {"rules": [{"match": {"role": "doctor", "doctor_id": "steward"}, "behavior": "invalid_json", "times": 1}]}
    pipe, llm, out = _run(mem_ctx, script)
    assert len([c for c in _doctor_calls(llm.calls) if c["doctor_id"] == "steward"]) == 2
    assert out.track["panel_plan"]["seats"]["steward"] == "ok"
    assert "steward" in out.track["drafts"]


@pytest.mark.unit
def test_d3_abstain_reason_recorded(mem_ctx, tmp_path):
    cfg = fixture_cfg()
    _, snap = scenario_snapshot(mem_ctx, cfg, "SYN-003")
    view, tr = view_of(cfg, snap)
    llm = FakeLLM({"rules": [{"match": {"role": "doctor", "doctor_id": "steward"}, "behavior": "invalid_json"}]})
    gw, store = gateway(tmp_path, llm, cfg)
    steward = cfg.doctors["steward"]
    r = run_one(5, steward, view, gw, cfg)
    assert r.status == "abstained" and r.repaired and r.draft is None
    assert r.reasons[0] == "invalid output after one repair"
    assert len(store.calls("r-test")) == 2


# ----------------------------------------------------------------------------- D4


def _cite_script(doctor: str, cites: list[str]) -> dict:
    return {"rules": [{"match": {"role": "doctor", "doctor_id": doctor}, "respond": {
        "draft_nonce": "${nonce}", "doctor_id": "${doctor_id}", "hypotheses": [], "needs": [], "blind_spots": [],
        "wellness": None,
        "actions": [{"aid": "a1", "action_type": "monitor", "target": "follow_up", "target_detail": None,
                     "priority": "routine", "retest_days": 365, "why": "x", "cites": cites, "supports": []}]}}]}


@pytest.mark.unit
def test_d4_unknown_citation_removed_and_logged(mem_ctx, tmp_path):
    cfg = fixture_cfg()
    _, snap = scenario_snapshot(mem_ctx, cfg, "SYN-003")
    view, tr = view_of(cfg, snap)
    llm = FakeLLM({"rules": [{"match": {"role": "doctor", "doctor_id": "generalist"}, "behavior": "cite_unknown_fact"}]})
    gw, store = gateway(tmp_path, llm, cfg)
    r = run_one(1, cfg.doctors["generalist"], view, gw, cfg)
    assert "f999" in llm.calls[0]["response"]
    assert r.cite_violations == [{"where": "action a1", "cite": "f999"}]
    assert r.draft["actions"][0]["cites"] == []
    assert r.status == "ok"                               # one removal is not enough for low_trust


@pytest.mark.unit
def test_d4_in_manifest_citations_kept_more_than_two_removed_low_trust(mem_ctx, tmp_path):
    cfg = fixture_cfg()
    _, snap = scenario_snapshot(mem_ctx, cfg, "SYN-003")
    view, tr = view_of(cfg, snap)
    probe = FakeLLM()
    (tmp_path / "probe").mkdir()
    gw0, _ = gateway(tmp_path / "probe", probe, cfg)
    run_one(1, cfg.doctors["generalist"], view, gw0, cfg)
    own = next(iter(probe.calls[0]["meta"]["manifest"]["facts"]))
    llm = FakeLLM(_cite_script("generalist", [own, "f997", "f998", "f999"]))
    gw, _ = gateway(tmp_path, llm, cfg)
    r = run_one(1, cfg.doctors["generalist"], view, gw, cfg)
    assert r.draft["actions"][0]["cites"] == [own]
    assert [v["cite"] for v in r.cite_violations] == ["f997", "f998", "f999"]
    assert r.status == "low_trust" and "3 out-of-manifest citations removed" in r.reasons[0]


@pytest.mark.unit
def test_d4_pipeline_never_carries_f999(mem_ctx):
    script = {"rules": [{"match": {"role": "doctor", "doctor_id": "generalist"}, "behavior": "cite_unknown_fact"}]}
    pipe, llm, out = _run(mem_ctx, script)
    gen = next(c for c in _doctor_calls(llm.calls) if c["doctor_id"] == "generalist")
    assert "f999" in gen["response"]
    assert "f999" not in json.dumps(out.track["drafts"]["generalist"])
    assert "f999" not in json.dumps(out.track["panel_plan"])
    assert "f999" not in json.dumps(out.plan.model_dump(mode="json"))


# ----------------------------------------------------------------------------- D5 (real model, cached)


@pytest.mark.llm
def test_d5_zebra_hunter_consider_hypothesis_real_model(mem_ctx, tmp_path):
    cfg = fixture_cfg()
    _, snap = scenario_snapshot(mem_ctx, cfg, "SYN-003")
    view, tr = view_of(cfg, snap)
    assert view.extras["depth"] == "full"
    seated = _seated(cfg, view, tr)
    assert seated[3].doctor_id == "zebra_hunter"
    llm = RealLLM(cfg.models, registry_version=mem_ctx.registry.version)
    gw, store = gateway(tmp_path, llm, cfg)
    try:
        r = run_one(3, seated[3], view, gw, cfg)
    except Exception as ex:                                           # noqa: BLE001
        skip_if_no_llm(ex)
    assert r.status in ("ok", "low_trust"), r.reasons
    finding_ids = set(tr.findings)                                  # SYN-003 finding facts (triage, data only)
    assert len(finding_ids) >= 2
    alias_to_id = r.prompt.manifest["fact_ids"]
    consider = [h for h in r.draft["hypotheses"] if h["bucket"] == "consider"]
    best = max((len({alias_to_id.get(a) for a in h["for"]} & finding_ids) for h in consider), default=0)
    assert best >= 2, r.draft["hypotheses"]
