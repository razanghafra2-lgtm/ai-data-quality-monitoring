"""A small, *safe* expression language for cross-column business rules.

Users write rules such as::

    ship_date >= order_date
    abs(total_amount - quantity * unit_price * (1 - discount_pct / 100)) <= 0.05
    notnull(termination_date) == (status == 'Terminated')
    days_between(birth_date, hire_date) >= 6570

Why not ``eval`` or ``DataFrame.eval``?  ``eval`` executes arbitrary Python (a rule
file could delete files). ``DataFrame.eval`` is safer but still exposes attribute
access and is hard to whitelist. Instead we parse with Python's ``ast`` module and
walk the tree, allowing only a short list of node types and functions. Anything
else (attribute access, subscripts, lambdas, imports, dunder names) raises
``UnsafeExpressionError`` before any data is touched.

Evaluation is vectorised: names resolve to whole pandas Series, so a rule over a
million rows costs a handful of NumPy operations rather than a Python loop.
"""

from __future__ import annotations

import ast
import operator as op

import numpy as np
import pandas as pd


class UnsafeExpressionError(ValueError):
    pass


_BINOPS = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv, ast.Mod: op.mod}
_CMPOPS = {ast.Eq: op.eq, ast.NotEq: op.ne, ast.Lt: op.lt, ast.LtE: op.le, ast.Gt: op.gt, ast.GtE: op.ge}


def _days_between(a, b):
    return (pd.to_datetime(b) - pd.to_datetime(a)).dt.days


def _lower(a):
    return a.astype("string").str.strip().str.lower()


_FUNCS = {
    "abs": lambda a: a.abs() if hasattr(a, "abs") else abs(a),
    "isnull": lambda a: a.isna(),
    "notnull": lambda a: a.notna(),
    "days_between": _days_between,
    "lower": _lower,
    "round": lambda a, n=0: a.round(int(n)),
}
NULL_AWARE_FUNCS = {"isnull", "notnull"}


def parse_rule(expr: str) -> ast.Expression:
    if len(expr) > 500:
        raise UnsafeExpressionError("Expression is too long.")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise UnsafeExpressionError(f"Invalid syntax: {exc.msg}") from exc
    allowed = (
        ast.Expression,
        ast.BinOp,
        ast.UnaryOp,
        ast.BoolOp,
        ast.Compare,
        ast.Call,
        ast.Name,
        ast.Constant,
        ast.Load,
        ast.And,
        ast.Or,
        ast.Not,
        ast.USub,
        ast.UAdd,
        *_BINOPS.keys(),
        *_CMPOPS.keys(),
    )
    for node in ast.walk(tree):
        if not isinstance(node, allowed):
            raise UnsafeExpressionError(f"'{type(node).__name__}' is not allowed in rules.")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCS or node.keywords:
                raise UnsafeExpressionError("Only these functions are allowed: " + ", ".join(sorted(_FUNCS)))
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise UnsafeExpressionError("Dunder names are not allowed.")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float, str, bool, type(None))):
            raise UnsafeExpressionError("Unsupported constant.")
    return tree


def referenced_columns(expr: str) -> set[str]:
    tree = parse_rule(expr)
    funcs = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call)}
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id not in funcs}


def uses_null_functions(expr: str) -> bool:
    tree = parse_rule(expr)
    return any(isinstance(n, ast.Call) and n.func.id in NULL_AWARE_FUNCS for n in ast.walk(tree))


def evaluate(expr: str, frame: pd.DataFrame) -> pd.Series:
    """Evaluate a rule on a typed DataFrame and return a boolean Series (True = passes)."""
    tree = parse_rule(expr)
    missing = referenced_columns(expr) - set(frame.columns)
    if missing:
        raise UnsafeExpressionError(f"Unknown column(s): {', '.join(sorted(missing))}")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return frame[node.id]
        if isinstance(node, ast.UnaryOp):
            v = ev(node.operand)
            if isinstance(node.op, ast.Not):
                return ~v.astype(bool) if hasattr(v, "astype") else (not v)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp):
            return _BINOPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.BoolOp):
            vals = [_as_bool(ev(v)) for v in node.values]
            out = vals[0]
            for v in vals[1:]:
                out = (out & v) if isinstance(node.op, ast.And) else (out | v)
            return out
        if isinstance(node, ast.Compare):
            left, result = ev(node.left), None
            for cmp_op, comp in zip(node.ops, node.comparators):
                right = ev(comp)
                r = _as_bool(_CMPOPS[type(cmp_op)](left, right))
                result = r if result is None else (result & r)
                left = right
            return result
        if isinstance(node, ast.Call):
            return _FUNCS[node.func.id](*[ev(a) for a in node.args])
        raise UnsafeExpressionError(type(node).__name__)

    out = ev(tree)
    if not isinstance(out, pd.Series):
        out = pd.Series(bool(out), index=frame.index)
    return _as_bool(out)


def _as_bool(v):
    if isinstance(v, pd.Series):
        return v.fillna(False).astype(bool)
    return np.bool_(v)
