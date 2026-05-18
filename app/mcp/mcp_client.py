import asyncio
import json
import shlex
import sys
from typing import Any

from langchain_mcp_adapters.client import MultiServerMCPClient


def _extract_calculator_payload(result: Any) -> dict[str, Any]:
    if isinstance(result, str):
        try:
            payload = json.loads(result)
            if isinstance(payload, dict):
                return payload
        except json.JSONDecodeError:
            return {"error": result}

    structured = getattr(result, "structuredContent", None)
    if structured is None and isinstance(result, dict):
        structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured

    content = getattr(result, "content", None)
    if content is None and isinstance(result, dict):
        content = result.get("content")
    if isinstance(content, list) and content:
        first_item: Any = content[0]
        if hasattr(first_item, "text"):
            text = getattr(first_item, "text")
            if isinstance(text, str):
                try:
                    payload = json.loads(text)
                    if isinstance(payload, dict):
                        return payload
                except json.JSONDecodeError:
                    return {"error": text}
        if isinstance(first_item, dict):
            if isinstance(first_item.get("json"), dict):
                return first_item["json"]
            text = first_item.get("text")
            if isinstance(text, str):
                try:
                    payload = json.loads(text)
                    if isinstance(payload, dict):
                        return payload
                except json.JSONDecodeError:
                    return {"error": text}

    raise RuntimeError("MCP tools/call returned no supported calculator payload.")


def _parse_stdio_command(command: str) -> tuple[str, list[str]]:
    args = shlex.split(command, posix=False)
    if not args:
        raise RuntimeError("MCP calculator command is empty.")
    return args[0].strip('"'), args[1:]


async def _invoke_calculator_via_mcp_async(
    expression: str,
    *,
    command: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    executable, executable_args = _parse_stdio_command(command)

    client = MultiServerMCPClient(
        {
            "calculator": {
                "transport": "stdio",
                "command": executable,
                "args": executable_args,
            }
        }
    )

    tools = await client.get_tools(server_name="calculator")
    calculator_tool = next((tool for tool in tools if getattr(tool, "name", "") == "calculator"), None)
    if calculator_tool is None:
        raise RuntimeError("MCP server did not expose a calculator tool.")

    tool_result = await calculator_tool.ainvoke({"expression": expression})
    return _extract_calculator_payload(tool_result)


def invoke_calculator_via_mcp(
    expression: str,
    *,
    command: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    return asyncio.run(
        _invoke_calculator_via_mcp_async(
            expression,
            command=command,
            timeout_seconds=timeout_seconds,
        )
    )


DEFAULT_MCP_CALCULATOR_COMMAND = f'"{sys.executable}" -m app.mcp_server.calculator_server'




