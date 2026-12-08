"""Per-run budget (designdoc2 P2-4). A run never fails for exceeding its budget: optional steps are skipped in
degrade_order, then remaining required calls degrade (a seat abstains, an adjudicator falls back to code), and the
run is marked degraded with the reasons."""
from __future__ import annotations


class Budget:
    def __init__(self, cfg: dict):
        self.max_calls = int(cfg.get("max_calls", 16))
        self.max_in = int(cfg.get("max_input_tokens", 120000))
        self.max_out = int(cfg.get("max_output_tokens", 20000))
        self.degrade_order = list(cfg.get("degrade_order", []))
        self.calls = 0
        self.tokens_in = 0
        self.tokens_out = 0
        self.cached_tokens = 0
        self.skipped: list[dict] = []

    def can_call(self, n: int = 1) -> bool:
        return self.calls + n <= self.max_calls and self.tokens_in < self.max_in and self.tokens_out < self.max_out

    @property
    def exhausted(self) -> bool:
        return not self.can_call()

    def charge(self, usage: dict) -> None:
        self.calls += 1
        self.tokens_in += int(usage.get("input_tokens", 0))
        self.tokens_out += int(usage.get("output_tokens", 0))
        self.cached_tokens += int(usage.get("cache_read_input_tokens", 0))

    def allow_optional(self, step: str, n: int = 1) -> bool:
        if self.can_call(n):
            return True
        self.skip(step, "budget exhausted")
        return False

    def skip(self, step: str, reason: str) -> None:
        self.skipped.append({"step": step, "reason": reason})

    @property
    def degraded(self) -> bool:
        return bool(self.skipped)

    def snapshot(self) -> dict:
        return {"limits": {"max_calls": self.max_calls, "max_input_tokens": self.max_in, "max_output_tokens": self.max_out},
                "used": {"calls": self.calls, "input_tokens": self.tokens_in, "output_tokens": self.tokens_out,
                         "cached_tokens": self.cached_tokens},
                "skipped": list(self.skipped)}
