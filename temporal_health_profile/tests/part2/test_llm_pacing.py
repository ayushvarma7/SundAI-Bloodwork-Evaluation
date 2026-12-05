"""Pacing for free and local models (VibeCoded PR-006): a concurrency cap and requests/tokens-per-minute windows in
the LiteLLM backend. Fake clock, fake router: instant, no network."""
from __future__ import annotations

import copy
import threading
import time
from types import SimpleNamespace

import pytest

from accum.llm_router import Deployment, LiteLLMBackend, Pacer, Profile, resolve_profile
from tests.part2.helpers import fixture_cfg

pytestmark = pytest.mark.unit


class FakeClock:
    def __init__(self):
        self.t, self.slept = 1000.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(round(s, 2))
        self.t += s


def _resp(tokens_in=100, tokens_out=50):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'), finish_reason="stop")],
                           usage=SimpleNamespace(prompt_tokens=tokens_in, completion_tokens=tokens_out,
                                                 prompt_tokens_details=None),
                           model="m", _hidden_params={"litellm_model_name": "groq/m"})


def _profile(**kw):
    return Profile(name="t", backend="litellm", tiers={"doctor": [Deployment("groq/m")]}, num_retries=0, **kw)


def test_rpm_window_makes_the_extra_request_wait_until_the_oldest_leaves():
    clk = FakeClock()
    p = Pacer(rpm=2, tpm=None, clock=clk, sleep=clk.sleep)
    p.reserve(10); p.reserve(10)
    assert clk.slept == []
    p.reserve(10)                                   # third in the same minute
    assert clk.slept == [60.01] and len(p.events) == 1      # the first two aged out of the window
    assert p.waited == pytest.approx(60.01)


def test_tpm_window_uses_actual_tokens_and_lets_an_oversized_request_through_alone():
    clk = FakeClock()
    p = Pacer(rpm=None, tpm=1000, clock=clk, sleep=clk.sleep)
    e = p.reserve(600)
    p.settle(e, 700)                                # the provider counted 700
    clk.t += 10
    p.reserve(400)                                  # 700 + 400 > 1000: wait for the first to age out
    assert clk.slept == [50.01]
    clk.t += 61                                     # window empty again
    p.reserve(5000)                                 # bigger than tpm, but alone: goes through
    assert clk.slept == [50.01]


def test_concurrency_one_serialises_five_parallel_callers():
    """The doctor runner submits five calls at once; with max_concurrency 1 only one is ever in flight."""
    state = {"now": 0, "max": 0}
    lock = threading.Lock()

    class SlowRouter:
        def completion(self, **kw):
            with lock:
                state["now"] += 1
                state["max"] = max(state["max"], state["now"])
            time.sleep(0.02)
            with lock:
                state["now"] -= 1
            return _resp()

    be = LiteLLMBackend(_profile(max_concurrency=1), router_factory=lambda spec: SlowRouter(),
                        clock=time.monotonic, sleep=time.sleep)
    threads = [threading.Thread(target=be.complete_json, kwargs=dict(tier="doctor", system="s", user="u",
                                                                     schema={"type": "object"})) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert state["max"] == 1 and be.network_calls == 5


def test_concurrency_cap_of_three_allows_up_to_three():
    state = {"now": 0, "max": 0}
    lock = threading.Lock()

    class SlowRouter:
        def completion(self, **kw):
            with lock:
                state["now"] += 1
                state["max"] = max(state["max"], state["now"])
            time.sleep(0.03)
            with lock:
                state["now"] -= 1
            return _resp()

    be = LiteLLMBackend(_profile(max_concurrency=3), router_factory=lambda spec: SlowRouter(),
                        clock=time.monotonic, sleep=time.sleep)
    threads = [threading.Thread(target=be.complete_json, kwargs=dict(tier="doctor", system="s", user="u",
                                                                     schema={"type": "object"})) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert 1 < state["max"] <= 3


def test_backend_paces_on_tokens_and_records_the_actual_usage():
    clk = FakeClock()
    router = SimpleNamespace(completion=lambda **kw: _resp(tokens_in=4000, tokens_out=1000))
    be = LiteLLMBackend(_profile(tpm=7000), router_factory=lambda spec: router, clock=clk, sleep=clk.sleep)
    be.complete_json(tier="doctor", system="s" * 4000, user="u" * 4000, schema={"type": "object"})
    pacer = be.pacer_for("doctor")
    assert [e[1] for e in pacer.events] == [5000]          # actual 4000 + 1000, not the 2000-token estimate
    be.complete_json(tier="doctor", system="s" * 4000, user="u" * 4000, schema={"type": "object"})
    assert clk.slept == [60.01] and be.paced_seconds == pytest.approx(60.01)   # 5000 + 2000 est > 7000


def test_deployment_limits_override_the_profile_and_are_not_sent_to_litellm():
    from accum.llm_router import router_spec

    prof = Profile(name="t", backend="litellm", num_retries=0, rpm=100, tpm=100000,
                   tiers={"doctor": [Deployment("groq/m", {"tpm": 500, "rpm": 3, "reasoning_effort": "low"})]})
    be = LiteLLMBackend(prof, router_factory=lambda spec: None, clock=FakeClock(), sleep=lambda s: None)
    pacer = be.pacer_for("doctor")
    assert (pacer.rpm, pacer.tpm) == (3, 500)
    params = router_spec(prof)["model_list"][0]["litellm_params"]
    assert "rpm" not in params and "tpm" not in params and params["reasoning_effort"] == "low"


def test_free_and_local_profiles_are_capped_and_groq_uses_separate_models_per_tier():
    models = copy.deepcopy(fixture_cfg().models)
    caps = {n: resolve_profile(models, n).max_concurrency for n in ("local", "colab", "gemini", "groq", "free")}
    assert caps == {"local": 1, "colab": 2, "gemini": 1, "groq": 1, "free": 1}
    assert resolve_profile(models, "claude").max_concurrency is None           # paid native path: unchanged
    groq = resolve_profile(models, "groq")
    primaries = {t: deps[0].model for t, deps in groq.tiers.items()}
    assert len(set(primaries.values())) == 3                                      # three separate Groq buckets
    assert groq.tpm and groq.tpm < 8000                                           # headroom under the measured limit
    assert not any("llama" in d.model for p in ("groq", "free")
                   for deps in resolve_profile(models, p).tiers.values() for d in deps if d.model.startswith("groq/"))
