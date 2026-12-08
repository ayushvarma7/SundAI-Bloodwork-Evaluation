"""Reference change value from the biological-variation table (designdoc2 P2-3, used by P2-5)."""
from __future__ import annotations

import math


def rcv_percent(cv_i: float, cv_a: float, z: float = 1.96) -> float:
    """RCV = sqrt(2) * z * sqrt(cv_a^2 + cv_i^2), as a percentage of the earlier value."""
    return math.sqrt(2) * z * math.sqrt(cv_a ** 2 + cv_i ** 2)


def rcv_for(table: dict[str, dict], concept_id: str, z: float = 1.96) -> float | None:
    row = table.get(concept_id)
    return None if row is None else rcv_percent(row["cv_i"], row["cv_a"], z)
