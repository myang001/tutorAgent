import traceback
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from app.agent import generate_questions
from app.config import Settings, get_settings

app = FastAPI(title="NSW Year 8 Maths Question Agent API", version="0.1.0")


class QuestionItem(BaseModel):
    question: str
    difficulty: Literal["easy", "medium", "hard"]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/questions", response_model=list[QuestionItem])
def get_questions(
    learning_area: str | None = Query(default=None, description="Math learning area"),
    count: int | None = Query(default=None, ge=1, description="Requested question count"),
    difficulty: Literal["easy", "medium", "hard"] | None = Query(
        default=None,
        description="Optional question difficulty: easy, medium, or hard",
    ),
) -> list[QuestionItem]:
    settings: Settings = get_settings()

    normalized_learning_area = (learning_area or "").strip() or settings.default_learning_area
    requested_count = count if count is not None else settings.default_count
    clamped_count = min(requested_count, settings.max_count)

    try:
        return generate_questions(
            learning_area=normalized_learning_area,
            count=clamped_count,
            difficulty=difficulty,
            settings=settings,
        )
    except Exception as exc:
        if settings.debug_errors:
            trace = traceback.format_exc()
            detail = f"OpenAI request failed: {exc}\n{trace}"
        else:
            detail = "OpenAI request failed."
        raise HTTPException(status_code=502, detail=detail) from exc
