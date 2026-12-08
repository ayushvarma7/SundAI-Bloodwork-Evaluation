"""Rule evaluation entry point (stand-in, ADR P2-001): variables in, fired rules out."""
from __future__ import annotations

from typing import Any, Iterable

from rules_track_standin.guideline import safe_expr
from rules_track_standin.guideline.rules import Rule


def evaluate(rules: Iterable[Rule], variables: dict[str, Any]) -> list[Rule]:
    """Return the rules whose trigger_expr holds. A missing variable is absent or None; comparisons with a missing
    value never hold, and missing(x) is true for it."""
    return [r for r in rules if safe_expr.evaluate(r.trigger_expr, variables)]
