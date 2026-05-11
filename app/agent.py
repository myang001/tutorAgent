import json
from typing import Any, cast

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.config import Settings


ALLOWED_DIFFICULTIES = {"easy", "medium", "hard"}
ALLOWED_OPTION_KEYS = {"A", "B", "C", "D"}

SYSTEM_PROMPT = """
You are a mathematics question generator for a Year 8 student in NSW, Australia.
Follow NSW Stage 4 curriculum expectations in difficulty, language, and topic depth.
Every question must be in problem-solving format (real-world or scenario-based, multi-step where appropriate).
Do not output drill-style, single-expression, or direct compute-only questions.
Return exactly a JSON array where each item is an object with:
- "question": non-empty string
- "difficulty": one of "easy", "medium", or "hard"
- "options": array of exactly 4 non-empty strings
- "correct_option_key": exactly one of "A", "B", "C", or "D"
- "correct_answer_text": must exactly match one option string and appear once only
- "solution_steps": non-empty array of strings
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
            raise ValueError("Each item must be a JSON object with question, options, and difficulty.")

        question = item.get("question")
        difficulty = item.get("difficulty")
        options = item.get("options")
        correct_option_key = item.get("correct_option_key")
        correct_answer_text = item.get("correct_answer_text")
        solution_steps = item.get("solution_steps")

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

        if not isinstance(correct_option_key, str):
            raise ValueError("Each item must include 'correct_option_key' as A, B, C, or D.")
        normalized_correct_option_key = correct_option_key.upper().strip()
        if normalized_correct_option_key not in ALLOWED_OPTION_KEYS:
            raise ValueError("'correct_option_key' must be one of A, B, C, or D.")

        if not isinstance(correct_answer_text, str) or not correct_answer_text.strip():
            raise ValueError("Each item must include non-empty 'correct_answer_text'.")
        normalized_correct_answer_text = correct_answer_text.strip()

        option_index_by_key = {"A": 0, "B": 1, "C": 2, "D": 3}
        keyed_correct_option = normalized_options[option_index_by_key[normalized_correct_option_key]]
        if keyed_correct_option.casefold() != normalized_correct_answer_text.casefold():
            raise ValueError("'correct_option_key' must point to the same value as 'correct_answer_text'.")

        correct_answer_occurrences = sum(
            1
            for option in normalized_options
            if option.casefold() == normalized_correct_answer_text.casefold()
        )
        if correct_answer_occurrences != 1:
            raise ValueError("'correct_answer_text' must match exactly one option.")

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
        parsed_item["correct_option_key"] = normalized_correct_option_key
        parsed_item["solution_steps"] = normalized_steps

        parsed.append(parsed_item)

    return parsed


def generate_questions(
    learning_area: str,
    count: int,
    difficulty: str | None,
    settings: Settings,
) -> list[dict[str, Any]]:
    if not settings.openai_api_key:
        raise RuntimeError("Missing OPENAI_API_KEY.")

    difficulty_instruction = (
        f"Target difficulty: {difficulty}. Use this exact difficulty for every question.\n"
        if difficulty
        else "Target difficulty: choose a balanced mix of easy, medium, and hard where suitable.\n"
    )
    user_prompt = (
        f"Learning area: {learning_area}\n"
        f"Number of questions: {count}\n"
        f"{difficulty_instruction}"
        "For each question, provide exactly 4 options and include the correct option using keys A-D.\n"
        "Include correct_answer_text and make sure it exactly matches one option only.\n"
        "Distractors must be plausible but incorrect, and options must be unique.\n"
        "Always include solution_steps for each question.\n"
        "Generate multiple-choice questions suitable for Year 8 NSW curriculum in problem-solving format only."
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
        )
    finally:
        http_client.close()

    if not questions:
        raise ValueError("No questions returned by LLM.")

    return questions[:count]
