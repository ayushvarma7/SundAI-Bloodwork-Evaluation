"""Helpers for LLM-path tests.

`run_or_skip` turns "no cached answer and no API key" into a skip: the LLM acceptance tests are real tests of
the model path and never fall back to anything fake.

`KeywordStubLLM` is a deterministic test double used ONLY by mechanics tests (marked unit) that check the code
around the LLM (provisional concepts, review caps, backfill bookkeeping, the question/answer loop). It is never
used for any extraction metric.
"""
from __future__ import annotations

import re

import pytest

from accum.llm_cache import CacheMiss, LLMUnavailable


def run_or_skip(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (CacheMiss, LLMUnavailable) as ex:
        pytest.skip(f"LLM path needs ANTHROPIC_API_KEY or a recorded cache entry: {ex}")


class KeywordStubLLM:
    """Answers narrow (single-concept) extraction requests by keyword: 'tick' mentions only."""

    network_calls = 0

    def complete_json(self, *, system, user, schema, mode=None, **_versions):
        doc = user.split("<<<", 1)[1].rsplit(">>>", 1)[0]
        if "mentions" in schema["properties"]:
            out = []
            for m in re.finditer(r"[^.\n]*\btick(s)?\b[^.\n]*", doc, flags=re.I):
                sentence = m.group(0).strip()
                negated = bool(re.search(r"\bno\b|\bdenies\b", sentence, flags=re.I))
                when = None
                for expr in ("over the weekend", "in May", "in the last year"):
                    if expr.lower() in sentence.lower():
                        when = expr
                        break
                out.append({"assertion": "absent" if negated else "present", "subject": "patient", "relation": None,
                            "value_number": None, "unit": None, "value_fields": [], "evidence": sentence,
                            "time_expression": when, "end_time_expression": None})
            return {"mentions": out}
        # full extraction: answer to a tick question
        facts = []
        if "tick" in user.lower() and re.search(r"\byes\b", doc, flags=re.I):
            facts.append({"concept_id": "c.tick_exposure", "assertion": "present", "subject": "patient",
                          "relation": None, "value_number": None, "unit": None, "value_fields": [],
                          "evidence": doc.strip().split("\n")[0][:80], "time_expression": "in May",
                          "end_time_expression": None, "is_correction": False})
        return {"facts": facts, "unmapped": []}
