"""Whitelisted expression checker and evaluator for rule trigger expressions (stand-in, ADR P2-001).

Grammar: names, numbers, True/False/None (lowercase true/false accepted, as rule tables write them), `and`/`or`/`not`, comparisons (== != < <= > >=, chained), unary minus,
and exactly one function: missing(<name>). Anything else (attribute access, subscripts, other calls, lambdas,
comprehensions, arithmetic) is rejected. Python's eval() is never used.
"""
from __future__ import annotations

import ast
from typing import Any

ALLOWED_FUNCTIONS = frozenset({"missing"})


class UnsafeExpressionError(ValueError):
    pass


_LITERALS = {"true": True, "false": False}

_CMP = {
    ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b,
}


def _check(node: ast.AST, names: set[str]) -> None:
    if isinstance(node, ast.Expression):
        _check(node.body, names)
    elif isinstance(node, ast.BoolOp):
        for v in node.values:
            _check(v, names)
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub)):
        _check(node.operand, names)
    elif isinstance(node, ast.Compare):
        if not all(type(op) in _CMP for op in node.ops):
            raise UnsafeExpressionError(f"operator not allowed: {[type(o).__name__ for o in node.ops]}")
        _check(node.left, names)
        for c in node.comparators:
            _check(c, names)
    elif isinstance(node, ast.Name):
        if node.id not in _LITERALS:
            names.add(node.id)
    elif isinstance(node, ast.Constant) and (node.value is None or isinstance(node.value, (bool, int, float))):
        pass
    elif isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in ALLOWED_FUNCTIONS:
            fn = node.func.id if isinstance(node.func, ast.Name) else type(node.func).__name__
            raise UnsafeExpressionError(f"function not allowed: {fn}")
        if node.keywords or len(node.args) != 1 or not isinstance(node.args[0], ast.Name):
            raise UnsafeExpressionError("missing() takes exactly one variable name")
        names.add(node.args[0].id)
    else:
        raise UnsafeExpressionError(f"syntax not allowed: {type(node).__name__}")


def check(expr: str) -> set[str]:
    """Validate an expression. Returns the variable names it uses. Raises UnsafeExpressionError."""
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as ex:
        raise UnsafeExpressionError(f"syntax error: {ex.msg}") from None
    names: set[str] = set()
    _check(tree, names)
    return names - {"True", "False", "None"}


def _ev(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _ev(node.body, env)
    if isinstance(node, ast.BoolOp):
        vals = (_ev(v, env) for v in node.values)
        return all(bool(v) for v in vals) if isinstance(node.op, ast.And) else any(bool(v) for v in vals)
    if isinstance(node, ast.UnaryOp):
        v = _ev(node.operand, env)
        if isinstance(node.op, ast.Not):
            return not bool(v)
        return None if v is None else -v
    if isinstance(node, ast.Compare):
        left = _ev(node.left, env)
        for op, comp in zip(node.ops, node.comparators):
            right = _ev(comp, env)
            if left is None or right is None:
                if isinstance(op, (ast.Eq, ast.NotEq)) and (left is None and right is None):
                    ok = isinstance(op, ast.Eq)
                else:
                    return False  # a comparison with a missing value never holds
            else:
                ok = _CMP[type(op)](left, right)
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.Name):
        if node.id in _LITERALS:
            return _LITERALS[node.id]
        return env.get(node.id)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Call):  # missing(x), checked already
        return env.get(node.args[0].id) is None
    raise UnsafeExpressionError(type(node).__name__)


def evaluate(expr: str, variables: dict[str, Any]) -> bool:
    check(expr)
    return bool(_ev(ast.parse(expr, mode="eval"), variables))
