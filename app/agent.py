import json
from typing import Any, cast

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.config import Settings


ALLOWED_DIFFICULTIES = {"easy", "medium", "hard"}

SYSTEM_PROMPT = """
You are a mathematics question generator for a Year 8 student in NSW, Australia.
Follow NSW Stage 4 curriculum expectations in difficulty, language, and topic depth.
Every question must be in problem-solving format (real-world or scenario-based, multi-step where appropriate).
Do not output drill-style, single-expression, or direct compute-only questions.
Return exactly a JSON array where each item is an object with:
- "question": non-empty string
- "difficulty": one of "easy", "medium", or "hard"
- if show_solution=true, include "solution_steps": non-empty array of strings
- if show_solution=false, do not include "solution_steps"
No markdown and no extra text.
""".strip()


def _extract_text_content(content: Any) -> str:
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


def _parse_questions(
    raw_text: str,
    requested_difficulty: str | None,
    show_solution: bool,
) -> list[dict[str, Any]]:
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"LLM returned invalid JSON: {exc}") from exc

    if not isinstance(data, list) or not data:
        raise ValueError("LLM response is not a non-empty JSON array.")

    parsed: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("Each item must be a JSON object with question and difficulty.")

        question = item.get("question")
        difficulty = item.get("difficulty")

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

        if show_solution:
            solution_steps = item.get("solution_steps")
            if not isinstance(solution_steps, list) or not solution_steps:
                raise ValueError("Each item must include non-empty 'solution_steps' when show_solution is true.")

            normalized_steps = [
                step.strip()
                for step in solution_steps
                if isinstance(step, str) and step.strip()
            ]
            if len(normalized_steps) != len(solution_steps):
                raise ValueError("'solution_steps' must contain non-empty strings only.")

            parsed_item["solution_steps"] = normalized_steps

        parsed.append(parsed_item)

    return parsed


def generate_questions(
    learning_area: str,
    count: int,
    difficulty: str | None,
    show_solution: bool,
    settings: Settings,
) -> list[dict[str, Any]]:
    if not settings.openai_api_key:
        raise RuntimeError("Missing OPENAI_API_KEY.")

    difficulty_instruction = (
        f"Target difficulty: {difficulty}. Use this exact difficulty for every question.\n"
        if difficulty
        else "Target difficulty: choose a balanced mix of easy, medium, and hard where suitable.\n"
    )
    solution_instruction = (
        "show_solution=true: include clear step-by-step solution_steps for each question.\n"
        if show_solution
        else "show_solution=false: do not include any solution, hint, or explanation fields.\n"
    )

    user_prompt = (
        f"Learning area: {learning_area}\n"
        f"Number of questions: {count}\n"
        f"{difficulty_instruction}"
        f"{solution_instruction}"
        "Generate questions suitable for Year 8 NSW curriculum in problem-solving format only."
    )

    verify_ssl = not settings.skip_ssl_verify
    http_client = httpx.Client(verify=verify_ssl, timeout=settings.openai_timeout_seconds)

    try:
        llm = ChatOpenAI(
            model=settings.openai_model,
            api_key=cast(Any, settings.openai_api_key),
            temperature=0.3,
            timeout=settings.openai_timeout_seconds,
            http_client=http_client,
        )
        response = llm.invoke(
            [
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=user_prompt),
            ]
        )
        raw_text = _extract_text_content(response.content)
        questions = _parse_questions(
            raw_text,
            requested_difficulty=difficulty,
            show_solution=show_solution,
        )
    finally:
        http_client.close()

    if not questions:
        raise ValueError("No questions returned by LLM.")

    return questions[:count]
