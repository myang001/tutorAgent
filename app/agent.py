import json
from typing import Any, cast

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from app.config import Settings
import logging

logger = logging.getLogger(__name__)


ALLOWED_DIFFICULTIES = {"easy", "medium", "hard"}
ALLOWED_OPTION_KEYS = {"A", "B", "C", "D"}
MAX_RETRIES_PER_QUESTION = 2

SYSTEM_PROMPT = """
You are a mathematics teacher for a Year 8 student in NSW, Australia.
Follow NSW Stage 4 curriculum expectations in difficulty, language, and topic depth to generate mathematics questions.
Every question must be in problem-solving format (real-world or scenario-based, multi-step where appropriate).
Do not output drill-style, single-expression, or direct compute-only questions.
For each generated question, silently do this workflow before writing JSON:
1) Must solve the question step by step and compute the final correct answer.
2) Must treat that computed correct answer as internal variable X
3) Must create another three plausible distractors from common mistakes (such as sign errors) and make sure they are not identical to X or each other after trimming whitespace and ignoring case.
4) Shuffle the four options in the final output, and set correct_option_key to the shuffled location of variable X in the options list of "A", "B", "C", or "D".
5) Must set correct_answer_text to the value of variable X.

Always include solution_steps for each question, showing the reasoning and calculations that lead to the correct answer.
Return exactly a JSON array where each item is an object with:
- "question": non-empty string
- "difficulty": one of "easy", "medium", or "hard"
- "options": array of exactly 4 non-empty strings
- "correct_option_key": exactly one of "A", "B", "C", or "D"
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
        if correct_option_key.upper().strip() not in ALLOWED_OPTION_KEYS:
            raise ValueError("'correct_option_key' must be one of A, B, C, or D.")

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
    difficulty_instruction = (
        f"Target difficulty: {difficulty}. Use this exact difficulty for every question.\n"
        if difficulty
        else "Target difficulty: choose a balanced mix of easy, medium, and hard where suitable.\n"
    )
    return (
        f"Learning area: {learning_area}\n"
        f"Number of questions: {count}\n"
        f"{difficulty_instruction}"
        "Generate multiple-choice questions suitable for Year 8 NSW curriculum in problem-solving format only."
    )


def _request_questions(
    llm: ChatOpenAI,
    learning_area: str,
    count: int,
    difficulty: str | None,
) -> list[dict[str, Any]]:
    user_prompt = _build_user_prompt(learning_area=learning_area, count=count, difficulty=difficulty)
    response = llm.invoke(
        [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=user_prompt),
        ]
    )
    raw_text = _extract_text_content(response.content)
    return _parse_questions(
        raw_text,
        requested_difficulty=difficulty,
    )


def _judge_question(llm_judge: ChatOpenAI, question: dict[str, Any]) -> tuple[bool, str]:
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
            learning_area=learning_area,
            count=count,
            difficulty=difficulty,
        )

        questions: list[dict[str, Any]] = []
        for index in range(count):
            candidate = (
                generated_batch[index]
                if index < len(generated_batch)
                else _request_questions(
                    llm=llm,
                    learning_area=learning_area,
                    count=1,
                    difficulty=difficulty,
                )[0]
            )
            retries = 0
            while True:
                is_valid, reason = _judge_question(llm_judge=llm_judge, question=candidate)
                logger.info(
                    "Judge result \- index=%s retries=%s is_valid=%s reason=%s",
                    index,
                    retries,
                    is_valid,
                    reason,
                )

                if is_valid:
                    questions.append(candidate)
                    break

                if retries >= MAX_RETRIES_PER_QUESTION:
                    raise ValueError(
                        "LLM judge rejected question after retries "
                        f"(index={index}, retries={MAX_RETRIES_PER_QUESTION}, reason={reason})."
                    )

                retries += 1
                candidate = _request_questions(
                    llm=llm,
                    learning_area=learning_area,
                    count=1,
                    difficulty=difficulty,
                )[0]
    finally:
        http_client.close()

    if not questions:
        raise ValueError("No questions returned by LLM.")

    return questions[:count]
