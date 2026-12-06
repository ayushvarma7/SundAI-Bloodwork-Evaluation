"""The model log (VibeCoded PR-009): the model's reasoning, when a provider returns it, is kept in the Part 2 cache and
the run store, comes back on cache hits, and scripts/show_reasoning.py reads it. Fake router; nothing needs a key."""
from __future__ import annotations

import copy
import json
import sqlite3
from types import SimpleNamespace

import pytest

from accum.llm_router import reasoning_text
from act.llm.client import LLMResult, RealLLM
from act.run.record import TABLES, RunStore

from tests.part2.helpers import fixture_cfg
from tests.part2.test_llm_router import GOOD, FakeRouter, _req

THOUGHT = "HbA1c 7.4 is above 6.5; one value, so repeat in 84 days before calling it diabetes."


def _resp_with_reasoning(content=GOOD, reasoning=THOUGHT, served="groq/openai/gpt-oss-120b"):
    msg = SimpleNamespace(content=content, reasoning=reasoning)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")],
                           usage=SimpleNamespace(prompt_tokens=900, completion_tokens=140, prompt_tokens_details=None),
                           model=served.split("/", 1)[-1], _hidden_params={"litellm_model_name": served})


@pytest.fixture()
def models():
    from accum import config

    config.settings()
    return copy.deepcopy(fixture_cfg().models)


@pytest.mark.unit
@pytest.mark.parametrize("message, expected", [
    (SimpleNamespace(content="{}", reasoning_content="from litellm"), "from litellm"),
    (SimpleNamespace(content="{}", reasoning="from groq"), "from groq"),
    (SimpleNamespace(content="{}", thinking_blocks=[{"type": "thinking", "thinking": "a"},
                                                    {"type": "thinking", "thinking": "b"}]), "a\n\nb"),
    (SimpleNamespace(content="{}", reasoning="   "), None),
    (SimpleNamespace(content="{}"), None),
])
def test_reasoning_text_reads_each_provider_shape(message, expected):
    assert reasoning_text(message) == expected


@pytest.mark.unit
def test_reasoning_is_returned_cached_and_replayed(models, tmp_path):
    router = FakeRouter(None, [_resp_with_reasoning()])
    llm = RealLLM(models, profile="groq", router_factory=lambda spec: router, cache_dir=str(tmp_path / "c"))
    live = llm.call(_req())
    assert live.reasoning == THOUGHT and live.data["actions"][0]["retest_days"] == 84
    [f] = list((tmp_path / "c").glob("*.json"))
    entry = json.loads(f.read_text())
    assert entry["response"]["reasoning"] == THOUGHT
    assert entry["response"]["role"] == "doctor" and entry["response"]["doctor_id"] == "generalist"
    assert "reasoning" not in entry["request"]           # the key is unchanged by PR-009
    hit = llm.call(_req())
    assert hit.cache_hit and hit.reasoning == THOUGHT and len(router.calls) == 1


@pytest.mark.unit
def test_truncated_answer_keeps_its_reasoning_for_the_log(models, tmp_path):
    r = _resp_with_reasoning(content='{"draft_nonce": "ab')
    r.choices[0].finish_reason = "length"
    llm = RealLLM(models, profile="groq", router_factory=lambda spec: FakeRouter(None, [r]),
                  cache_dir=str(tmp_path / "c"))
    res = llm.call(_req())
    assert res.data is None and res.error == "invalid_json" and res.reasoning == THOUGHT
    assert list((tmp_path / "c").glob("*.json")) == []   # still never cached


@pytest.mark.unit
def test_run_store_logs_reasoning(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    store.log_call("r1", _req(), LLMResult(json.loads(GOOD), "groq/openai/gpt-oss-120b", {"input_tokens": 9},
                                           reasoning=THOUGHT))
    store.log_call("r1", _req(), LLMResult(json.loads(GOOD), "fake", {}))          # a model with no reasoning
    a, b = store.calls("r1")
    assert a["reasoning"] == THOUGHT and b["reasoning"] is None


@pytest.mark.unit
def test_old_run_store_gains_the_column_and_keeps_its_rows(tmp_path):
    path = tmp_path / "old.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE calls (" + TABLES["calls"].replace(", reasoning TEXT", "") + ")")
    db.execute("INSERT INTO calls (run_id, role, blocks, meta, response) VALUES ('r0', 'doctor', '[]', '{}', '{}')")
    db.commit()
    db.close()
    store = RunStore(path)
    [old] = store.calls("r0")
    assert old["role"] == "doctor" and old["reasoning"] is None
    store.log_call("r1", _req(), LLMResult({}, "m", {}, reasoning="new"))
    assert store.calls("r1")[0]["reasoning"] == "new"
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.db.execute("UPDATE calls SET reasoning='x' WHERE run_id='r0'")
    RunStore(path)                                        # reopening does not add the column twice


@pytest.mark.unit
def test_show_reasoning_filters_and_prints(tmp_path, capsys):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "show_reasoning", Path(__file__).resolve().parents[2] / "scripts" / "show_reasoning.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def entry(name, blocks, schema_props, response, at):
        (tmp_path / f"{name}.json").write_text(json.dumps({
            "recorded_at": at, "request": {"model": "groq/openai/gpt-oss-120b", "effort": "low", "blocks": blocks,
                                           "schema": {"properties": {k: {} for k in schema_props}}},
            "response": response}))

    entry("a" * 12, ["CASE  SYN-006  as of 2026-05-11"], ["doctor_id", "draft_nonce", "actions"],
          {"data": {"doctor_id": "generalist", "actions": []}, "usage": {"input_tokens": 1000, "output_tokens": 300},
           "served_model": "groq/openai/gpt-oss-120b", "reasoning": "No referral: every value is normal.",
           "role": "doctor", "doctor_id": "generalist"}, "2026-12-06T10:00:00")
    entry("b" * 12, ["CASE  SYN-006  as of 2026-05-11"], ["violations"],      # pre-PR-009 entry: no role stored
          {"data": {"violations": []}, "usage": {"input_tokens": 500, "output_tokens": 50},
           "served_model": "groq/openai/gpt-oss-20b"}, "2026-12-05T10:00:00")
    entry("c" * 12, ["CASE  SYN-003  as of 2026-05-11"], ["doctor_id", "draft_nonce"],
          {"data": {"doctor_id": "x"}, "usage": {}, "reasoning": "other case"}, "2026-12-06T11:00:00")

    assert mod.main(["--cache-dir", str(tmp_path), "--case", "SYN-006", "--step", "doctor"]) == 0
    out = capsys.readouterr().out
    assert "No referral: every value is normal." in out and "doctor (generalist)" in out
    assert "other case" not in out and "1 answer(s)" in out and "1 with reasoning" in out

    assert mod.main(["--cache-dir", str(tmp_path), "--case", "SYN-006", "--step", "critic"]) == 0
    out = capsys.readouterr().out
    assert "critic" in out and "no reasoning recorded" in out          # step inferred from the schema

    assert mod.main(["--cache-dir", str(tmp_path), "--summary"]) == 0
    out = capsys.readouterr().out
    assert "3 answers" in out and "doctor" in out and "critic" in out
