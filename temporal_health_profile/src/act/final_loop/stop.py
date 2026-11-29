"""Stop conditions for the final loop (designdoc2 P2-12)."""
from __future__ import annotations


def plan_signature(plan) -> tuple:
    return tuple(sorted(
        (tuple(sorted(fr.rule["rule_id"] for fr in e.rule_items)),
         tuple(sorted((p["key"], p["action_type"], p.get("priority"), p.get("retest_days")) for p in e.panel_items)),
         tuple(sorted((c["type"], c["a"], c["b"], c.get("handled") or "") for c in e.conflicts)), e.frozen)
        for e in plan.entries))


def open_conflicts(plan) -> list[dict]:
    return [dict(c, entry_id=e.entry_id) for e in plan.entries if not e.frozen for c in e.conflicts
            if not c.get("handled")]


def conflict_state(plan) -> frozenset:
    return frozenset((c["type"], c["a"], c["b"]) for c in open_conflicts(plan))


def stop_check(plan, *, history: list[tuple], states: list[frozenset], pass_no: int, max_passes: int,
               budget_exhausted: bool) -> str | None:
    if not open_conflicts(plan):
        return "no_open_conflicts"
    if history and len(history) >= 2 and history[-1] == history[-2]:
        return "no_change"
    if pass_no >= max_passes:
        return "max_passes"
    if budget_exhausted:
        return "budget"
    return None


def oscillating(states: list[frozenset]) -> set:
    """Conflicts whose state returned to one seen in an earlier (not the immediately previous) pass."""
    if len(states) < 3:
        return set()
    cur = states[-1]
    if cur and any(cur == s for s in states[:-2]):
        return set(cur)
    return set()
