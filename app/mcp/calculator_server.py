from typing import Any

from mcp.server.fastmcp import FastMCP

from app.calculator_core import calculate_expression

mcp = FastMCP("local-calculator")


def _calculator_result(expression: str) -> dict[str, Any]:
    try:
        value = calculate_expression(expression)
        result_value: int | float = int(value) if value.is_integer() else value
        return {"expression": expression, "result": result_value}
    except Exception as exc:  # noqa: BLE001
        return {"expression": expression, "error": str(exc)}


@mcp.tool(description="Evaluate an arithmetic expression safely.")
def calculator(expression: str) -> dict[str, Any]:
    return _calculator_result(expression)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

