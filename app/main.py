import traceback
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.agent import generate_questions
from app.config import Settings, get_settings

app = FastAPI(title="NSW Year 8 Maths Question Agent API", version="0.1.0")
static_dir = Path(__file__).resolve().parent / "static"

app.mount("/static", StaticFiles(directory=static_dir), name="static")


class QuestionItem(BaseModel):
    question: str
    difficulty: Literal["easy", "medium", "hard"]
    solution_steps: list[str] | None = None


class ErrorResponse(BaseModel):
    detail: str


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(static_dir / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}



@app.get(
    "/questions",
    responses={502: {"model": ErrorResponse, "description": "OpenAI provider failure"}},
    response_model_exclude_none=True,
)
def get_questions(
    learning_area: Annotated[str | None, Query(description="Math learning area")] = None,
    count: Annotated[int | None, Query(ge=1, description="Requested question count")] = None,
    difficulty: Annotated[
        Literal["easy", "medium", "hard"] | None,
        Query(description="Optional question difficulty: easy, medium, or hard"),
    ] = None,
    show_solution: Annotated[
        bool | None,
        Query(description="Whether to include step-by-step solutions in the response"),
    ] = None,
) -> list[QuestionItem]:
    settings: Settings = get_settings()

    normalized_learning_area = (learning_area or "").strip() or settings.default_learning_area
    requested_count = count if count is not None else settings.default_count
    clamped_count = min(requested_count, settings.max_count)
    effective_show_solution = settings.default_show_solution if show_solution is None else show_solution

    try:
        generated_questions: list[dict[str, Any]] = generate_questions(
            learning_area=normalized_learning_area,
            count=clamped_count,
            difficulty=difficulty,
            show_solution=effective_show_solution,
            settings=settings,
        )
        question_items: list[QuestionItem] = [QuestionItem.model_validate(item) for item in generated_questions]
        return question_items
    except Exception as exc:
        if settings.debug_errors:
            trace = traceback.format_exc()
            detail = f"OpenAI request failed: {exc}\n{trace}"
        else:
            detail = "OpenAI request failed."
        raise HTTPException(status_code=502, detail=detail) from exc
