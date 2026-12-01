"""Adapter shim between Part 2's rules binding and the REAL rules track (ADR P2-001).

Part 2 reaches the rules track through four entry points named in ``config/rules_track.yaml``:

* loader     ``(rules_dir) -> [Rule with .to_dict()]``
* evaluator  ``(rules, variables) -> fired [Rule]``
* checker    ``(expr) -> set of variable names``; raises ``checker_error`` on unsafe syntax
* checker_error

The rules team's code (repo root ``backend/app/guideline/``) does not have exactly these signatures:

* ``rules.load_rules()`` takes **no path**. It reads the module global ``RULES_DIR`` (env var ``RULES_DIR`` or
  ``<repo>/rules``) and is ``@lru_cache``d. We therefore point ``RULES_DIR`` at the requested directory, clear the
  cache, call it, then restore the old value and clear the cache again, all under one process-wide lock so that a
  concurrent caller (for example the rules team's own API in the same process) never sees our directory.
* ``engine.evaluate_rules(env)`` iterates ``load_rules()`` itself (so it needs ``RULES_DIR`` pointed at the same
  table), skips rules whose ``pathway`` is not ``"any"`` or ``env["pathway"]``, and calls ``safe_expr.evaluate``,
  which **raises** on any variable name missing from ``env``. Their normalizer always builds a full env. We build
  the same shape: every name referenced by any rule in the table defaults to ``None``, overlaid with Part 2's
  variables, plus ``pathway`` set exactly as ``normalizer.normalize`` does (``"B"`` if ``has_diabetes`` else
  ``"A"``).
* ``safe_expr.names_in(expr)`` is the checker (it compiles through the whitelist and raises ``ExprError``).

Nothing here re-implements loading, validation or evaluation: every decision is made by the rules team's code.
The only Part 2 policy added is the **unmapped-variable exclusion** in :func:`evaluate` (see there).

Importing ``backend.app.guideline`` needs the repository root on ``sys.path`` (``backend/`` is a namespace
package). ``api.py`` (FastAPI) is never imported.
"""
from __future__ import annotations

import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

REPO_ROOT = Path(__file__).resolve().parents[3]  # .../temporal_health_profile/src/act/ -> repo root
if str(REPO_ROOT) not in sys.path:
    sys.path.append(str(REPO_ROOT))

from backend.app.guideline import engine as _engine  # noqa: E402
from backend.app.guideline import rules as _rules  # noqa: E402
from backend.app.guideline import safe_expr as _safe_expr  # noqa: E402

Rule = _rules.Rule
CheckError = _safe_expr.ExprError
"""The rules track's own expression error (``safe_expr.ExprError``, a ``ValueError``)."""

_LOCK = threading.RLock()
_DIR_OF: dict[Any, Path] = {}  # Rule (frozen, hashable) -> table it was loaded from; fallback for plain lists


class RuleList(list):
    """A list of the rules team's ``Rule`` objects that remembers which ``rules_dir`` it was loaded from.

    The real engine evaluates whatever table ``RULES_DIR`` points at, so the evaluator needs this directory.
    """

    def __init__(self, rules: Iterable[Any], rules_dir: Path):
        super().__init__(rules)
        self.rules_dir = Path(rules_dir)


@contextmanager
def _rules_dir(path: Path) -> Iterator[None]:
    """Temporarily point the rules track at ``path`` (lock held; cache cleared on entry and exit)."""
    with _LOCK:
        old = _rules.RULES_DIR
        _rules.RULES_DIR = Path(path)
        _rules.load_rules.cache_clear()
        try:
            yield
        finally:
            _rules.RULES_DIR = old
            _rules.load_rules.cache_clear()


def load_rules(rules_dir: str | Path) -> RuleList:
    """Load ``rule_table.csv`` + ``action_vocab.csv`` from ``rules_dir`` with the rules team's loader.

    All validation is theirs (duplicate ``rule_id``, priority, pathway in A/B/any, non-empty source and section,
    trigger syntax). Their errors propagate unchanged (``ValueError`` / ``ExprError``).
    """
    d = Path(rules_dir)
    with _rules_dir(d):
        out = RuleList(_rules.load_rules(), d)
    for r in out:
        _DIR_OF[r] = d
    return out


def check(expr: str) -> set[str]:
    """Variable names referenced by ``expr``, via the rules team's ``names_in`` (raises ``CheckError`` if unsafe)."""
    return set(_safe_expr.names_in(expr))


def _dir_for(rules: Iterable[Any]) -> Path:
    d = getattr(rules, "rules_dir", None)
    if d is not None:
        return Path(d)
    dirs = {_DIR_OF.get(r) for r in rules}
    dirs.discard(None)
    if len(dirs) != 1:
        raise ValueError("rules_track_shim.evaluate: pass the list returned by load_rules (rules_dir unknown)")
    return dirs.pop()


def evaluate(rules: Iterable[Any], variables: dict[str, Any]) -> list[Any]:
    """Return the rules (``Rule`` objects from ``rules``) that the rules team's engine fires on ``variables``.

    Steps, all under the lock:

    1. Point ``RULES_DIR`` at the table ``rules`` was loaded from.
    2. Build the full env their engine expects: every name referenced by any rule in that table (``names_in``)
       defaults to ``None`` (their convention for an absent lab: comparisons are False, ``missing(x)`` is True),
       then Part 2's ``variables`` are overlaid.
    3. ``env["pathway"] = "B" if env.get("has_diabetes") else "A"``, mirroring ``normalizer.normalize``.
    4. Call the real ``engine.evaluate_rules(env)`` (it applies the pathway filter and the evaluator).
    5. Restore ``RULES_DIR``.

    The result keeps only rules whose ``rule_id`` is in ``rules`` and that reference **no variable absent from
    ``variables``**. Part 2's variable builder emits every variable mapped in ``variables.yaml`` (``None`` when
    the value is missing), so a name absent from ``variables`` is *unmapped*: Part 2 has no way to know its value.
    Their engine would see ``None`` for it, which makes negations true (``not on_statin``), so such a rule could
    fire on information we never had. ``config_loader`` warns at startup that these rules "can never fire"; this
    exclusion makes that statement true.
    """
    rules = list(rules) if not isinstance(rules, list) else rules
    d = _dir_for(rules)
    wanted = {r.rule_id for r in rules}
    with _rules_dir(d):
        table = _rules.load_rules()
        refs = {r.rule_id: _safe_expr.names_in(r.trigger_expr) for r in table}
        env: dict[str, Any] = {n: None for names in refs.values() for n in names}
        env.update(variables)
        env["pathway"] = "B" if env.get("has_diabetes") else "A"
        fired = _engine.evaluate_rules(env)
    fired_ids = {r.rule_id for r, _ in fired if not (refs[r.rule_id] - variables.keys())}
    return [r for r in rules if r.rule_id in wanted and r.rule_id in fired_ids]
