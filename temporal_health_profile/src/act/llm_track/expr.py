"""Minimal whitelist AST evaluator for seat and triage conditions (designdoc2 5.7; ADR P2-002: the rules team's
safe_expr has no attribute access (`flags.x`) and raises on unknown names, so this is a separate, smaller
whitelist).

Allowed: names, `flags.<name>` attribute access, string/number/bool constants, and/or/not, == != < <= > >=,
parentheses. Unknown names and flags evaluate to False. Never calls eval().
"""
from __future__ import annotations

import ast
from typing import Any

_CMP = {ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b,
        ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b}


class ExprError(ValueError):
    pass


def _ev(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _ev(node.body, env)
    if isinstance(node, ast.BoolOp):
        vals = [_ev(v, env) for v in node.values]
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not _ev(node.operand, env)
    if isinstance(node, ast.Compare):
        left = _ev(node.left, env)
        for op, comp in zip(node.ops, node.comparators):
            if type(op) not in _CMP:
                raise ExprError(f"operator not allowed: {type(op).__name__}")
            right = _ev(comp, env)
            if not _CMP[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        obj = env.get(node.value.id) or {}
        return bool(obj.get(node.attr, False)) if isinstance(obj, dict) else False
    if isinstance(node, ast.Name):
        return env.get(node.id, False)
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float, bool)):
        return node.value
    raise ExprError(f"syntax not allowed: {type(node).__name__}")


def evaluate(expr: str, env: dict[str, Any]) -> bool:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as ex:
        raise ExprError(f"syntax error in {expr!r}: {ex.msg}") from None
    return bool(_ev(tree, env))
