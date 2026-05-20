import asyncio
from concurrent.futures import Future
import json
import shlex
import logging
import sys
from threading import Lock, Thread
from typing import Any, Coroutine, TypeVar

from langchain_core.tools.base import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient

logger = logging.getLogger(__name__)

T = TypeVar("T")

_CLIENT_CACHE_LOCK = Lock()
_CALCULATOR_CLIENTS: dict[str, MultiServerMCPClient] = {}

def _run_async(coroutine: Coroutine[Any, Any, T]) -> T:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)

    result_future: Future[T] = Future()

    def runner() -> None:
        try:
            result_future.set_result(asyncio.run(coroutine))
        except Exception as exc:  # noqa: BLE001
            result_future.set_exception(exc)

    thread = Thread(target=runner, daemon=True)
    thread.start()
    thread.join()
    return result_future.result()

def _build_calculator_client(command: str) -> MultiServerMCPClient:
    args = shlex.split(command, posix=False)
    if not args:
        raise RuntimeError("MCP calculator command is empty.")
    executable = args[0].strip('"')
    executable_args = args[1:]

    return MultiServerMCPClient(
        {
            "calculator": {
                "transport": "stdio",
                "command": executable,
                "args": executable_args,
            }
        }
    )


def _get_or_create_calculator_client(command: str) -> MultiServerMCPClient:
    with _CLIENT_CACHE_LOCK:
        cached_client = _CALCULATOR_CLIENTS.get(command)
        if cached_client is not None:
            logger.info(f"Calculator client {command} is already cached.")
            return cached_client

        client = _build_calculator_client(command)
        _CALCULATOR_CLIENTS[command] = client
        return client

def _extract_calculator_payload(result: Any) -> dict[str, Any]:
    if isinstance(result, str):
        payload = _parse_json_payload(result)
        if payload is not None:
            return payload
        return {"error": result}

    structured = getattr(result, "structuredContent", None)
    if structured is None and isinstance(result, dict):
        structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured

    content = getattr(result, "content", None)
    if content is None and isinstance(result, dict):
        content = result.get("content")
    content_payload = _extract_content_payload(content)
    if content_payload is not None:
        return content_payload

    raise RuntimeError("MCP tools/call returned no supported calculator payload.")

def _extract_content_payload(content: Any) -> dict[str, Any] | None:
    if not isinstance(content, list) or not content:
        return None

    first_item: Any = content[0]
    if hasattr(first_item, "text"):
        text = getattr(first_item, "text")
        if isinstance(text, str):
            return _parse_json_payload(text) or {"error": text}

    if not isinstance(first_item, dict):
        return None

    json_payload = first_item.get("json")
    if isinstance(json_payload, dict):
        return json_payload

    text = first_item.get("text")
    if isinstance(text, str):
        return _parse_json_payload(text) or {"error": text}

    return None

def _parse_json_payload(text: str) -> dict[str, Any] | None:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None

    return payload if isinstance(payload, dict) else None


def get_calculator_mcp_tools(
        *,
        command: str,
        timeout_seconds: float,
) -> list[BaseTool]:
    command = command.format(sys=sys)
    return _run_async(
        _get_calculator_mcp_tools_async(
            command=command,
            timeout_seconds=timeout_seconds,
        )
    )

async def _get_calculator_mcp_tools_async(
    *,
    command: str,
    timeout_seconds: float,
) -> list[BaseTool]:
    # Timeout is accepted for interface stability with existing callers.
    _ = timeout_seconds
    client = _get_or_create_calculator_client(command)
    return await client.get_tools(server_name="calculator")

def _find_calculator_tool(tools: list[BaseTool]) -> BaseTool:
    calculator_tool = next((tool for tool in tools if getattr(tool, "name", "") == "calculator"), None)
    if calculator_tool is None:
        raise RuntimeError("MCP server did not expose a calculator tool.")
    return calculator_tool

def invoke_mcp_tool(
        tool: BaseTool,
        arguments: dict[str, Any],
        *,
        timeout_seconds: float,
) -> Any:
    return _run_async(
        _invoke_mcp_tool_async(
            tool,
            arguments,
            timeout_seconds=timeout_seconds,
        )
    )

async def _invoke_mcp_tool_async(
    tool: BaseTool,
    arguments: dict[str, Any],
    *,
    timeout_seconds: float,
) -> Any:
    # Timeout is accepted for interface stability with existing callers.
    _ = timeout_seconds
    return await tool.ainvoke(arguments)
