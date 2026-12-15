import pytest

from backend.agent.calculator import CalculatorError, calculator_tool, evaluate


def test_formulas():
    assert evaluate(
        "operating_profit / revenue * 100", {"operating_profit": 2490, "revenue": 12450}
    ) == pytest.approx(20.0)
    assert evaluate(
        "(revenue - prev_revenue) / prev_revenue * 100", {"revenue": 12450, "prev_revenue": 11200}
    ) == pytest.approx(11.1607, rel=1e-4)
    assert evaluate("1,000 + 2 ** 3 - -1") == 1009
    assert evaluate("round(abs(-2.345), 2) + max(1, 2) + min(3, 4) + sqrt(16)") == pytest.approx(
        2.35 + 2 + 3 + 4
    )


@pytest.mark.parametrize(
    "expr",
    ["__import__('os').system('ls')", "().__class__", "lambda: 1", "[1, 2]", "x if True else 1", "open('f')",
     "2 ** 100", "1 / 0", "'a' * 3", "True + 1", "a.b"],
)  # fmt: skip
def test_rejects_unsafe_or_invalid(expr):
    with pytest.raises(CalculatorError):
        evaluate(expr, {"a": 1})


def test_unknown_variable_and_too_long():
    with pytest.raises(CalculatorError, match="unknown variable"):
        evaluate("revenue / 2")
    with pytest.raises(CalculatorError, match="too long"):
        evaluate("1+" * 200 + "1")


def test_tool_wrapper_never_raises():
    assert calculator_tool("1 / 0")["error"] == "division by zero"
    assert calculator_tool("2 * x", {"x": 3})["result"] == 6
