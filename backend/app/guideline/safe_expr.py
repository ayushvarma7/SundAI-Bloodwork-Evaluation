"""Whitelisted expression evaluator for rule triggers. Never calls eval().

Null semantics: any comparison involving None is False; arithmetic with None is None.
"""
from __future__ import annotations

import ast
import operator
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

_CMP = {
    ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt,
    ast.GtE: operator.ge, ast.Eq: operator.eq, ast.NotEq: operator.ne,
}
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_CONSTS = {"true": True, "false": False, "null": None, "True": True, "False": False, "None": None}
_FUNCS = {"present", "missing", "count"}

# Variables whose threshold crossings count toward "relative exceedance"
EXCEEDANCE_VARS = {"hba1c", "fpg", "ldl", "hdl", "tg", "tc", "uacr", "egfr", "sbp", "dbp", "creatinine"}


class ExprError(ValueError):
    pass


@dataclass
class EvalTrace:
    names: set[str] = field(default_factory=set)
    crossings: list[tuple[str, float, float]] = field(default_factory=list)  # (var, value, threshold)


@lru_cache(maxsize=512)
def compile_expr(src: str) -> ast.Expression:
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as e:
        raise ExprError(f"syntax error in {src!r}: {e}") from e
    _check(tree.body, src)
    return tree


def _check(node: ast.AST, src: str) -> None:
    ok = (
        isinstance(node, (ast.BoolOp, ast.UnaryOp, ast.Compare, ast.BinOp, ast.Name, ast.Constant, ast.Call))
    )
    if not ok:
        raise ExprError(f"disallowed syntax {type(node).__name__} in {src!r}")
    if isinstance(node, ast.BoolOp):
        for v in node.values:
            _check(v, src)
    elif isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.Not, ast.USub)):
            raise ExprError(f"disallowed unary op in {src!r}")
        _check(node.operand, src)
    elif isinstance(node, ast.Compare):
        if not all(type(o) in _CMP for o in node.ops):
            raise ExprError(f"disallowed comparison in {src!r}")
        _check(node.left, src)
        for c in node.comparators:
            _check(c, src)
    elif isinstance(node, ast.BinOp):
        if type(node.op) not in _BIN:
            raise ExprError(f"disallowed operator in {src!r}")
        _check(node.left, src)
        _check(node.right, src)
    elif isinstance(node, ast.Constant):
        if not isinstance(node.value, (int, float, str, bool, type(None))):
            raise ExprError(f"disallowed constant in {src!r}")
    elif isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCS or node.keywords:
            raise ExprError(f"disallowed call in {src!r}")
        for a in node.args:
            _check(a, src)


def names_in(src: str) -> set[str]:
    tree = compile_expr(src)
    return {
        n.id for n in ast.walk(tree)
        if isinstance(n, ast.Name) and n.id not in _CONSTS and n.id not in _FUNCS
    }


def evaluate(src: str, env: dict[str, Any], trace: EvalTrace | None = None) -> Any:
    tree = compile_expr(src)
    unknown = names_in(src) - env.keys()
    if unknown:
        raise ExprError(f"unknown variable(s) {sorted(unknown)} in {src!r}")
    return _eval(tree.body, env, trace if trace is not None else EvalTrace())


def _eval(node: ast.AST, env: dict[str, Any], tr: EvalTrace) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in _CONSTS:
            return _CONSTS[node.id]
        tr.names.add(node.id)
        return env[node.id]
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            for v in node.values:
                if not _eval(v, env, tr):
                    return False
            return True
        for v in node.values:
            if _eval(v, env, tr):
                return True
        return False
    if isinstance(node, ast.UnaryOp):
        val = _eval(node.operand, env, tr)
        if isinstance(node.op, ast.Not):
            return not val
        return None if val is None else -val
    if isinstance(node, ast.BinOp):
        a, b = _eval(node.left, env, tr), _eval(node.right, env, tr)
        if a is None or b is None:
            return None
        return _BIN[type(node.op)](a, b)
    if isinstance(node, ast.Compare):
        operands = [node.left, *node.comparators]
        vals = [_eval(o, env, tr) for o in operands]
        pending: list[tuple[str, float, float]] = []
        for i, op in enumerate(node.ops):
            a, b = vals[i], vals[i + 1]
            if a is None or b is None:
                return False
            if not _CMP[type(op)](a, b):
                return False
            # record var-vs-number crossings for exceedance ranking
            la, lb = operands[i], operands[i + 1]
            if isinstance(la, ast.Name) and la.id in EXCEEDANCE_VARS and isinstance(b, (int, float)) and not isinstance(b, bool):
                pending.append((la.id, float(a), float(b)))
            elif isinstance(lb, ast.Name) and lb.id in EXCEEDANCE_VARS and isinstance(a, (int, float)) and not isinstance(a, bool):
                pending.append((lb.id, float(b), float(a)))
        tr.crossings.extend(pending)
        return True
    if isinstance(node, ast.Call):
        fn = node.func.id
        if fn in ("present", "missing"):
            if len(node.args) != 1:
                raise ExprError(f"{fn}() takes one argument")
            v = _eval(node.args[0], env, tr)
            return (v is not None) if fn == "present" else (v is None)
        if fn == "count":
            return sum(1 for a in node.args if _eval(a, env, tr))
    raise ExprError(f"cannot evaluate {ast.dump(node)}")
