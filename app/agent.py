import json
import logging
import re
from difflib import SequenceMatcher
from typing import Any, Literal, cast

import httpx
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from app.config import Settings
from app.graph.prebuilt import run_prebuilt_react_graph
from app.mcp_server.mcp_client import get_calculator_mcp_tools, invoke_mcp_tool
from app.storage import get_recent_question_signatures, question_md5

logger = logging.getLogger(__name__)

ALLOWED_DIFFICULTIES = {"easy", "medium", "hard"}
MAX_RETRIES_PER_QUESTION = 2
SIMILARITY_THRESHOLD = 0.88
HISTORICAL_LOOKBACK_LIMIT = 500
TOOL_HISTORY_LOOKBACK_LIMIT = 80


class GeneratedQuestionSchema(BaseModel):
    question: str
    difficulty: Literal["easy", "medium", "hard"]
    options: list[str] = Field(min_length=4, max_length=4)
    correct_answer_text: str
    solution_steps: list[str] = Field(min_length=1)

SYSTEM_PROMPT = """
You are a mathematics teacher for a Year 8 student in NSW, Australia.
Follow NSW Stage 4 curriculum expectations in difficulty, language, and topic depth to generate mathematics questions.
For each generated question, silently do this workflow before writing JSON:
1) Must solve the question step by step and compute the final correct answer.
2) Must treat that computed correct answer as internal variable X
3) Must create another three plausible distractors from common mistakes (such as sign errors) and make sure they are not identical to X or each other after trimming whitespace and ignoring case.
4) Shuffle the four options in the final output.
5) Must set correct_answer_text to the value of variable X.

Before writing the final JSON, use these tools as needed:
- `question_duplicate_check`
- `question_similarity_check`
- `calculator` for exact arithmetic calculations only.

Should check duplicate question and similar question first before calling tool `calculator`, and if the question is flagged as duplicate or too similar, must revise the question and check again until it is not flagged or you have tried 3 times. If after 3 tries it is still flagged, then abandon that question and move on to the next one.

Always include solution_steps for each question, showing the reasoning and calculations that lead to the correct answer.
Return exactly a JSON array where each item is an object with:
- "question": non-empty string
- "difficulty": one of "easy", "medium", or "hard"
- "options": array of exactly 4 non-empty strings
- "correct_answer_text": must exactly match one option string and appear once only
- "solution_steps": non-empty array of strings
No markdown and no extra text.
""".strip()

JUDGE_SYSTEM_PROMPT = """
You are a strict maths answer validator for Year 8 NSW questions.
Given a question object containing question text, options, correct_answer_text, and solution_steps:
- Verify whether correct_answer_text is mathematically correct for the question.
- Verify whether solution_steps logically support that answer.
Return exactly one JSON object:
{"is_valid": true|false, "reason": "short reason"}
No markdown and no extra text.
""".strip()


def _extract_text_content(content: Any) -> str:
    """Extract plain text from LLM response content blocks.

    Args:
        content: Raw content returned by the LLM.

    Returns:
        str: Flattened text representation.
    """
    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(parts)

    return str(content)


def _serialize_tool_result(result: Any) -> str:
    """Serialize tool results into a text payload for ToolMessage.

    Args:
        result: Tool return value.

    Returns:
        str: JSON/text serialized tool payload.
    """
    if isinstance(result, str):
        return result
    if isinstance(result, (dict, list)):
        return json.dumps(result, ensure_ascii=True)
    return str(result)


def _invoke_tool_impl(
    tool_name: str,
    tool_impl: Any,
    tool_args: dict[str, Any],
    settings: Settings,
) -> Any:
    """Invoke either MCP-backed or local tools using a shared interface.

    Args:
        tool_name: Name of the requested tool.
        tool_impl: Bound tool implementation instance.
        tool_args: Normalized arguments for invocation.
        settings: Runtime settings used for timeout configuration.

    Returns:
        Any: Raw tool response.
    """
    if tool_name == "calculator":
        logger.info("tool calculator is invoked via MCP")
        return invoke_mcp_tool(
            tool_impl,
            tool_args,
            timeout_seconds=settings.mcp_calculator_timeout_seconds,
        )

    return tool_impl.invoke(tool_args)


def _parse_questions(
    raw_text: str,
    requested_difficulty: str | None,
) -> list[dict[str, Any]]:
    """Validate and normalize question payloads returned by the LLM.

    Args:
        raw_text: Raw JSON text from model output.
        requested_difficulty: Optional enforced difficulty.

    Returns:
        list[dict[str, Any]]: Normalized question objects.

    Raises:
        ValueError: If JSON/schema/content validation fails.
    """
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"LLM returned invalid JSON: {exc}") from exc

    if not isinstance(data, list) or not data:
        raise ValueError("LLM response is not a non-empty JSON array.")

    try:
        schema_validated_items = TypeAdapter(list[GeneratedQuestionSchema]).validate_python(data)
    except ValidationError as exc:
        raise ValueError(f"LLM response failed schema validation: {exc}") from exc

    parsed: list[dict[str, Any]] = []
    for item in schema_validated_items:
        question = item.question
        difficulty = item.difficulty
        options = item.options
        correct_answer_text = item.correct_answer_text
        solution_steps = item.solution_steps

        if not isinstance(question, str) or not question.strip():
            raise ValueError("Each item must include a non-empty 'question' string.")
        if not isinstance(difficulty, str) or difficulty.lower().strip() not in ALLOWED_DIFFICULTIES:
            raise ValueError("Each item must include difficulty: easy, medium, or hard.")

        normalized_difficulty = difficulty.lower().strip()
        if requested_difficulty and normalized_difficulty != requested_difficulty:
            raise ValueError("LLM response difficulty does not match requested difficulty.")

        parsed_item: dict[str, Any] = {
            "question": question.strip(),
            "difficulty": normalized_difficulty,
        }

        if not isinstance(options, list) or len(options) != 4:
            raise ValueError("Each item must include 'options' with exactly 4 entries.")

        normalized_options = [
            option.strip()
            for option in options
            if isinstance(option, str) and option.strip()
        ]
        if len(normalized_options) != 4:
            raise ValueError("'options' must contain 4 non-empty strings.")

        normalized_option_keys = [option.casefold() for option in normalized_options]
        if len(set(normalized_option_keys)) != 4:
            raise ValueError("'options' must be unique so there is only one valid correct answer.")


        if not isinstance(correct_answer_text, str) or not correct_answer_text.strip():
            raise ValueError("Each item must include non-empty 'correct_answer_text'.")
        normalized_correct_answer_text = correct_answer_text.strip()

        correct_answer_occurrences = sum(
            1
            for option in normalized_options
            if option.casefold() == normalized_correct_answer_text.casefold()
        )
        if correct_answer_occurrences != 1:
            raise ValueError("'correct_answer_text' must match exactly one option.")

        # Use answer text as source of truth and derive the final key from options.
        # This avoids misgrading when the LLM key is incorrect after option shuffling.
        derived_correct_option_key = next(
            key
            for key, option in zip(["A", "B", "C", "D"], normalized_options)
            if option.casefold() == normalized_correct_answer_text.casefold()
        )

        if not isinstance(solution_steps, list) or not solution_steps:
            raise ValueError("Each item must include non-empty 'solution_steps'.")

        normalized_steps = [
            step.strip()
            for step in solution_steps
            if isinstance(step, str) and step.strip()
        ]
        if len(normalized_steps) != len(solution_steps):
            raise ValueError("'solution_steps' must contain non-empty strings only.")

        parsed_item["options"] = normalized_options
        parsed_item["correct_option_key"] = derived_correct_option_key
        parsed_item["correct_answer_text"] = normalized_correct_answer_text
        parsed_item["solution_steps"] = normalized_steps

        parsed.append(parsed_item)

    return parsed


def _build_user_prompt(learning_area: str, count: int, difficulty: str | None) -> str:
    """Build the generation prompt with target topic and difficulty.

    Args:
        learning_area: Requested curriculum area.
        count: Number of questions requested.
        difficulty: Optional fixed difficulty.

    Returns:
        str: User prompt for the generator model.
    """
    difficulty_instruction = (
        f"Target difficulty: {difficulty}. Use this exact difficulty for every question.\n"
        if difficulty
        else "Target difficulty: choose a balanced mix of easy, medium, and hard where suitable.\n"
    )
    return (
        f"Learning area: {learning_area}\n"
        f"Number of questions: {count}\n"
        f"{difficulty_instruction}"
        "Generate multiple-choice questions suitable for Year 8 NSW curriculum only."
    )


def _normalize_question_text(text: str, abstract_numbers: bool) -> str:
    """Normalize question text to support novelty comparisons.

    Args:
        text: Raw question text.
        abstract_numbers: Whether to replace numeric values with placeholders.

    Returns:
        str: Normalized comparable form.
    """
    normalized = text.lower().strip()
    if abstract_numbers:
        normalized = re.sub(r"\d+(?:\.\d+)?", " <n> ", normalized)
    normalized = re.sub(r"[^a-z0-9\s<>]", " ", normalized)
    return " ".join(normalized.split())


def _find_similarity_conflict(
    question_text: str,
    historical_texts: list[str],
    historical_md5s: set[str],
) -> str | None:
    """Detect whether a candidate question duplicates historical content.

    Args:
        question_text: Candidate question stem.
        historical_texts: Previously accepted question stems.
        historical_md5s: MD5 signatures for exact duplicate checks.

    Returns:
        str | None: Conflict reason when found, otherwise None.
    """
    if question_md5(question_text) in historical_md5s:
        return "duplicate question stem"

    candidate = _normalize_question_text(question_text, abstract_numbers=False)
    candidate_template = _normalize_question_text(question_text, abstract_numbers=True)
    if not candidate:
        return "question text became empty after normalization"

    for existing in historical_texts:
        existing_raw = existing.strip()
        if not existing_raw:
            continue

        normalized_existing = _normalize_question_text(existing_raw, abstract_numbers=False)
        normalized_existing_template = _normalize_question_text(existing_raw, abstract_numbers=True)

        if candidate_template == normalized_existing_template:
            return "same template as an existing question"

        score_raw = SequenceMatcher(None, candidate, normalized_existing).ratio()
        score_template = SequenceMatcher(None, candidate_template, normalized_existing_template).ratio()
        score = max(score_raw, score_template)
        if score >= SIMILARITY_THRESHOLD:
            return f"too similar to existing question (similarity={score:.2f})"

    return None


def _request_questions(
    llm: ChatOpenAI,
    settings: Settings,
    db_path: str,
    learning_area: str,
    count: int,
    difficulty: str | None,
) -> list[dict[str, Any]]:
    """Run generator tool-loop and return validated question payloads.

    Args:
        llm: Question generation model.
        settings: Runtime settings.
        db_path: SQLite database path.
        learning_area: Requested curriculum area.
        count: Number of questions requested.
        difficulty: Optional fixed difficulty.

    Returns:
        list[dict[str, Any]]: Validated generated questions.

    Raises:
        RuntimeError: If MCP calculator tool is unavailable.
        ValueError: If model output remains invalid.
    """
    cached_signatures: list[dict[str, str]] | None = None

    def get_cached_signatures() -> list[dict[str, str]]:
        """Fetch and cache recent signatures for duplicate checks.

        Returns:
            list[dict[str, str]]: Recent question signatures.
        """
        nonlocal cached_signatures
        if cached_signatures is None:
            cached_signatures = get_recent_question_signatures(
                db_path=db_path,
                learning_area=learning_area,
                difficulty=difficulty,
                limit=TOOL_HISTORY_LOOKBACK_LIMIT,
            )
        assert cached_signatures is not None
        return cached_signatures

    def normalize_tool_args(tool_name: str, raw_args: Any) -> dict[str, Any]:
        """Normalize tool call arguments emitted by the LLM.

        Args:
            tool_name: Name of tool being called.
            raw_args: Raw args payload from the model.

        Returns:
            dict[str, Any]: Normalized argument dictionary.
        """
        if isinstance(raw_args, dict):
            return raw_args

        if isinstance(raw_args, str):
            stripped = raw_args.strip()
            if stripped.startswith("{"):
                try:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, dict):
                        return parsed
                except json.JSONDecodeError:
                    pass

            arg_key = "expression" if tool_name == "calculator" else "question_text"
            return {arg_key: raw_args}

        return {}

    @tool("question_duplicate_check")
    def question_duplicate_check(question_text: str) -> str:
        """Check whether a question is an exact duplicate of recent history."""
        logger.info("tool question_duplicate_check is invoked")
        signatures = get_cached_signatures()
        candidate_md5 = question_md5(question_text)
        duplicate = any(item["question_md5"] == candidate_md5 for item in signatures)
        payload = {
            "question_text": question_text,
            "question_md5": candidate_md5,
            "is_duplicate": duplicate,
        }
        return json.dumps(payload, ensure_ascii=True)

    @tool("question_similarity_check")
    def question_similarity_check(question_text: str) -> str:
        """Check whether a question is too similar to recent history."""
        logger.info("tool question_similarity_check is invoked")
        signatures = get_cached_signatures()
        historical_texts = [item["question"] for item in signatures]
        historical_md5s = {item["question_md5"] for item in signatures}
        similarity_reason = _find_similarity_conflict(
            question_text=question_text,
            historical_texts=historical_texts,
            historical_md5s=historical_md5s,
        )
        payload = {
            "question_text": question_text,
            "is_too_similar": bool(similarity_reason),
            "reason": similarity_reason or "",
        }
        return json.dumps(payload, ensure_ascii=True)

    calculator_tools = get_calculator_mcp_tools(
        command=settings.mcp_calculator_command,
        timeout_seconds=settings.mcp_calculator_timeout_seconds,
    )
    calculator_tool = next(
        (tool_impl for tool_impl in calculator_tools if getattr(tool_impl, "name", "") == "calculator"),
        None,
    )
    if calculator_tool is None:
        raise RuntimeError("MCP server did not expose a calculator tool.")
    logger.info("MCP calculator tool is registered")

    tool_registry = {
        "question_duplicate_check": question_duplicate_check,
        "question_similarity_check": question_similarity_check,
        "calculator": calculator_tool,
    }
    user_prompt = _build_user_prompt(learning_area=learning_area, count=count, difficulty=difficulty)

    # Prefer pre-built LangGraph orchestration when supported by the runtime model.
    prebuilt_raw_text = run_prebuilt_react_graph(
        llm=llm,
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        tools=list(tool_registry.values()),
        max_tool_rounds=4,
    )
    if prebuilt_raw_text is not None and prebuilt_raw_text.strip():
        return _parse_questions(
            prebuilt_raw_text,
            requested_difficulty=difficulty,
        )

    llm_with_tools = llm.bind_tools(list(tool_registry.values()))
    request_chain = (
        ChatPromptTemplate.from_messages(
            [
                ("system", SYSTEM_PROMPT),
                ("human", "{user_prompt}"),
            ]
        )
        | RunnableLambda(lambda prompt_value: llm_with_tools.invoke(prompt_value.to_messages()))
    )

    response = request_chain.invoke({"user_prompt": user_prompt})
    messages: list[Any] = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ]
    messages.append(response)

    follow_up_chain = RunnableLambda(lambda payload: llm_with_tools.invoke(payload["messages"]))
    max_tool_rounds = 4
    current_round = 0
    while current_round < max_tool_rounds:
        tool_calls = getattr(response, "tool_calls", []) or []
        if not tool_calls:
            break

        for call in tool_calls:
            tool_name = str(call.get("name", ""))
            tool_impl = tool_registry.get(tool_name)
            if not tool_impl:
                continue
            tool_args = normalize_tool_args(tool_name, call.get("args"))
            try:
                tool_result = _serialize_tool_result(
                    _invoke_tool_impl(
                        tool_name=tool_name,
                        tool_impl=tool_impl,
                        tool_args=tool_args,
                        settings=settings,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                tool_result = json.dumps(
                    {
                        "tool": tool_name,
                        "args": tool_args,
                        "error": str(exc),
                    },
                    ensure_ascii=True,
                )
            messages.append(
                ToolMessage(
                    content=tool_result,
                    tool_call_id=str(call.get("id", "")),
                    name=tool_name,
                )
            )

        response = follow_up_chain.invoke({"messages": messages})
        messages.append(response)
        current_round += 1

    remaining_tool_calls = getattr(response, "tool_calls", []) or []
    if remaining_tool_calls:
        logger.warning(
            "Tool loop reached max rounds (%s). Forcing final JSON response without further tool calls.",
            max_tool_rounds,
        )
        response = llm.invoke(
            messages
            + [
                HumanMessage(
                    content=(
                        "Now return the final JSON array response only. "
                        "Do not call any tools."
                    )
                )
            ]
        )

    raw_text = _extract_text_content(response.content)
    if not raw_text.strip():
        raise ValueError("LLM returned empty content after tool execution.")
    return _parse_questions(
        raw_text,
        requested_difficulty=difficulty,
    )


def _judge_question(llm_judge: ChatOpenAI, question: dict[str, Any]) -> tuple[bool, str]:
    """Validate a generated question using a secondary judge model.

    Args:
        llm_judge: Judge model instance.
        question: Candidate question payload.

    Returns:
        tuple[bool, str]: Validation result and reason.

    Raises:
        ValueError: If judge output is malformed.
    """
    judge_payload = {
        "question": question.get("question"),
        "options": question.get("options"),
        "correct_answer_text": question.get("correct_answer_text"),
        "solution_steps": question.get("solution_steps"),
    }
    response = llm_judge.invoke(
        [
            SystemMessage(content=JUDGE_SYSTEM_PROMPT),
            HumanMessage(content=json.dumps(judge_payload, ensure_ascii=True)),
        ]
    )
    raw_text = _extract_text_content(response.content)
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"LLM judge returned invalid JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise ValueError("LLM judge response must be a JSON object.")

    is_valid = payload.get("is_valid")
    reason = payload.get("reason")
    if not isinstance(is_valid, bool):
        raise ValueError("LLM judge response must include boolean 'is_valid'.")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("LLM judge response must include non-empty string 'reason'.")

    return is_valid, reason.strip()


def generate_questions(
    learning_area: str,
    count: int,
    difficulty: str | None,
    settings: Settings,
) -> list[dict[str, Any]]:
    """Generate, validate, and deduplicate questions for API responses.

    Args:
        learning_area: Requested curriculum area.
        count: Number of questions required.
        difficulty: Optional fixed difficulty.
        settings: Runtime settings containing model and DB configuration.

    Returns:
        list[dict[str, Any]]: Final accepted question set.

    Raises:
        RuntimeError: If required model settings are missing.
        ValueError: If no acceptable questions are produced.
    """
    if not settings.openai_api_key:
        raise RuntimeError("Missing OPENAI_API_KEY.")
    if not settings.openai_judge_model:
        raise RuntimeError("Missing OPENAI_JUDGE_MODEL.")

    verify_ssl = not settings.skip_ssl_verify
    http_client = httpx.Client(verify=verify_ssl, timeout=settings.openai_timeout_seconds)

    try:
        llm = ChatOpenAI(
            model=settings.openai_model,
            api_key=cast(Any, settings.openai_api_key),
            temperature=0.1,
            timeout=settings.openai_timeout_seconds,
            http_client=http_client,
        )
        llm_judge = ChatOpenAI(
            model=settings.openai_judge_model,
            api_key=cast(Any, settings.openai_api_key),
            temperature=0,
            timeout=settings.openai_timeout_seconds,
            http_client=http_client,
        )

        generated_batch = _request_questions(
            llm=llm,
            settings=settings,
            db_path=settings.sqlite_path,
            learning_area=learning_area,
            count=count,
            difficulty=difficulty,
        )

        historical_signatures = get_recent_question_signatures(
            db_path=settings.sqlite_path,
            learning_area=learning_area,
            difficulty=difficulty,
            limit=HISTORICAL_LOOKBACK_LIMIT,
        )
        historical_texts = [item["question"] for item in historical_signatures]
        historical_md5s = {item["question_md5"] for item in historical_signatures}

        questions: list[dict[str, Any]] = []
        for index in range(count):
            candidate = (
                generated_batch[index]
                if index < len(generated_batch)
                else _request_questions(
                    llm=llm,
                    settings=settings,
                    db_path=settings.sqlite_path,
                    learning_area=learning_area,
                    count=1,
                    difficulty=difficulty,
                )[0]
            )
            retries = 0
            while True:
                is_valid, reason = _judge_question(llm_judge=llm_judge, question=candidate)
                logger.info(
                    "Judge result - index=%s retries=%s is_valid=%s reason=%s",
                    index,
                    retries,
                    is_valid,
                    reason,
                )

                if is_valid:
                    similarity_reason = _find_similarity_conflict(
                        question_text=str(candidate.get("question", "")),
                        historical_texts=historical_texts,
                        historical_md5s=historical_md5s,
                    )
                    if not similarity_reason:
                        questions.append(candidate)
                        accepted_question_text = str(candidate.get("question", ""))
                        historical_texts.append(accepted_question_text)
                        historical_md5s.add(question_md5(accepted_question_text))
                        break

                    logger.info(
                        "Novelty rejection - index=%s retries=%s reason=%s",
                        index,
                        retries,
                        similarity_reason,
                    )
                    reason = similarity_reason

                if retries >= MAX_RETRIES_PER_QUESTION:
                    raise ValueError(
                        "Question rejected after retries "
                        f"(index={index}, retries={MAX_RETRIES_PER_QUESTION}, reason={reason})."
                    )

                retries += 1
                candidate = _request_questions(
                    llm=llm,
                    settings=settings,
                    db_path=settings.sqlite_path,
                    learning_area=learning_area,
                    count=1,
                    difficulty=difficulty,
                )[0]
    finally:
        http_client.close()

    if not questions:
        raise ValueError("No questions returned by LLM.")

    return questions[:count]
