import logging
from typing import Any

from langchain_core.messages import HumanMessage

logger = logging.getLogger(__name__)


def _supports_prebuilt_graph_model(llm: Any) -> bool:
    """Determine whether an LLM instance is suitable for LangGraph pre-built execution.

    Args:
        llm: Model object used for question generation.

    Returns:
        bool: True when the model appears to be a real LangChain runtime model.
    """
    model_module = getattr(llm.__class__, "__module__", "")
    return isinstance(model_module, str) and model_module.startswith("langchain")


def run_prebuilt_react_graph(
    *,
    llm: Any,
    system_prompt: str,
    user_prompt: str,
    tools: list[Any],
    max_tool_rounds: int,
) -> str | None:
    """Run a pre-built ReAct graph and return final model text.

    Args:
        llm: Bound chat model instance.
        system_prompt: Global system instructions for generation.
        user_prompt: User request to execute.
        tools: Tool list exposed to the model.
        max_tool_rounds: Desired cap for tool rounds.

    Returns:
        str | None: Final model text when execution succeeds, otherwise None.
    """
    if not _supports_prebuilt_graph_model(llm):
        return None

    try:
        from langgraph.prebuilt import create_react_agent
    except ImportError:
        logger.info("langgraph is not installed; using manual tool loop fallback")
        return None

    try:
        graph = create_react_agent(
            model=llm,
            tools=tools,
            prompt=system_prompt,
        )
        result = graph.invoke(
            {"messages": [HumanMessage(content=user_prompt)]},
            config={"recursion_limit": max(4, (max_tool_rounds * 2) + 2)},
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Pre-built LangGraph execution failed; using fallback loop: %s", exc)
        return None

    messages = result.get("messages") if isinstance(result, dict) else None
    if not isinstance(messages, list) or not messages:
        return None

    final_content = getattr(messages[-1], "content", None)
    return final_content if isinstance(final_content, str) else str(final_content)

