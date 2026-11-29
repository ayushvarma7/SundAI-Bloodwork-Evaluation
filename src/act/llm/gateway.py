"""Every LLM call in a run goes through here: budget check, call, record (prompt + response + tokens), charge."""
from __future__ import annotations

import threading

from accum.llm_cache import LLMRefused
from act.llm.client import LLMRequest, LLMResult


class Gateway:
    def __init__(self, llm, budget, store, run_id: str):
        self.llm = llm
        self.budget = budget
        self.store = store
        self.run_id = run_id
        self._lock = threading.Lock()

    def reserve(self, n: int = 1) -> bool:
        with self._lock:
            return self.budget.can_call(n)

    def call(self, req: LLMRequest, *, optional_step: str | None = None, required_step: str | None = None,
             reserved: bool = False) -> LLMResult | None:
        """Returns None when the budget refuses the call (the caller degrades)."""
        with self._lock:
            if not reserved and not self.budget.can_call():
                self.budget.skip(optional_step or required_step or req.role, "budget exhausted")
                return None
        try:
            res = self.llm.call(req)
        except LLMRefused as ex:
            res = LLMResult(data=None, model="refused", usage={}, error=f"refused: {ex}")
        with self._lock:
            self.store.log_call(self.run_id, req, res)
            self.budget.charge(res.usage or {})
        return res
