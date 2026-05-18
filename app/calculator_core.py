import ast
from typing import Any


_ALLOWED_CALC_BIN_OPS: dict[type[ast.operator], Any] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: lambda a, b: a ** b,
}

_ALLOWED_CALC_UNARY_OPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: lambda a: +a,
    ast.USub: lambda a: -a,
}


def calculate_expression(expression: str) -> float:
    """Safely evaluate arithmetic expressions with numeric literals only."""
    parsed = ast.parse(expression, mode="eval")

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_CALC_BIN_OPS:
            return float(_ALLOWED_CALC_BIN_OPS[type(node.op)](_eval(node.left), _eval(node.right)))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_CALC_UNARY_OPS:
            return float(_ALLOWED_CALC_UNARY_OPS[type(node.op)](_eval(node.operand)))
        raise ValueError("Unsupported expression. Use numbers and arithmetic operators only.")

    return _eval(parsed)

