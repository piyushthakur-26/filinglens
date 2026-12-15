"""Safe calculator tool. The LLM never does arithmetic: every derived number (margin, growth, ratio) is computed here
and logged with its inputs, so the verifier can check it.

Expressions are parsed with `ast` and evaluated node by node (never `eval`). Only numbers, named variables,
+ - * / ** (small exponents), unary minus, parentheses, and a few functions are allowed.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from collections.abc import Callable, Mapping
from typing import Any

_BINARY: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_UNARY: dict[type[ast.unaryop], Callable[[float], float]] = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS: dict[str, Callable[..., float]] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
}
MAX_EXPRESSION_CHARS = 300
# Thousands separators only (1,000 and Indian 1,53,670) - not argument commas in round(x, 2).
_THOUSANDS = re.compile(r"(?<=\d),(?=(?:\d{2},)*\d{3}(?!\d))")


class CalculatorError(ValueError):
    pass


def _eval(node: ast.AST, variables: Mapping[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return _eval(node.body, variables)
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id not in variables:
            raise CalculatorError(f"unknown variable {node.id!r}")
        return float(variables[node.id])
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _eval(node.left, variables), _eval(node.right, variables)
        if isinstance(node.op, ast.Pow) and abs(right) > 12:
            raise CalculatorError("exponent too large")
        if isinstance(node.op, ast.Div) and right == 0:
            raise CalculatorError("division by zero")
        return _BINARY[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand, variables))
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _FUNCS
        and not node.keywords
    ):
        args = [_eval(a, variables) for a in node.args]
        if node.func.id == "round" and len(args) == 2:
            return float(round(args[0], int(args[1])))
        try:
            return float(_FUNCS[node.func.id](*args))
        except (ValueError, TypeError, OverflowError) as err:
            raise CalculatorError(f"{node.func.id}: {err}") from err
    raise CalculatorError(f"unsupported expression element: {type(node).__name__}")


def evaluate(expression: str, variables: Mapping[str, float] | None = None) -> float:
    """Evaluate an arithmetic expression, e.g. `evaluate("pat / revenue * 100", {"pat": 600, "revenue": 8940})`."""
    if len(expression) > MAX_EXPRESSION_CHARS:
        raise CalculatorError("expression too long")
    try:
        tree = ast.parse(_THOUSANDS.sub("", expression), mode="eval")
    except SyntaxError as err:
        raise CalculatorError(f"invalid expression: {err.msg}") from err
    try:
        result = _eval(tree, variables or {})
    except OverflowError as err:
        raise CalculatorError("result too large") from err
    if math.isnan(result) or math.isinf(result):
        raise CalculatorError("result is not finite")
    return result


def calculator_tool(expression: str, variables: Mapping[str, float] | None = None) -> dict[str, Any]:
    """Tool wrapper: returns a result dict instead of raising, for logging/LLM use."""
    try:
        return {
            "expression": expression,
            "variables": dict(variables or {}),
            "result": evaluate(expression, variables),
        }
    except CalculatorError as err:
        return {"expression": expression, "variables": dict(variables or {}), "error": str(err)}
