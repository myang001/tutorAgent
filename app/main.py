import traceback
from pathlib import Path
from threading import Lock
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agent import generate_questions
from app.config import Settings, get_settings

app = FastAPI(title="NSW Year 8 Maths Question Agent API", version="0.1.0")
static_dir = Path(__file__).resolve().parent / "static"

app.mount("/static", StaticFiles(directory=static_dir), name="static")


class QuestionItem(BaseModel):
    question_id: str
    question: str
    difficulty: Literal["easy", "medium", "hard"]
    options: list[str]


class InternalQuestionItem(BaseModel):
    question: str
    difficulty: Literal["easy", "medium", "hard"]
    options: list[str]
    correct_option_key: Literal["A", "B", "C", "D"]
    solution_steps: list[str]


class ErrorResponse(BaseModel):
    detail: str


class SubmitAnswerItem(BaseModel):
    question_id: str
    selected_option_key: Literal["A", "B", "C", "D"]


class SubmitAnswersRequest(BaseModel):
    answers: list[SubmitAnswerItem] = Field(min_length=1)


class SubmitAnswerResult(BaseModel):
    question_id: str
    difficulty: Literal["easy", "medium", "hard"]
    selected_option_key: Literal["A", "B", "C", "D"]
    correct_option_key: Literal["A", "B", "C", "D"]
    is_correct: bool
    solution_steps: list[str]


class SubmitAnswersSummary(BaseModel):
    total: int
    correct: int
    incorrect: int
    score_percent: float


class SuccessRateStats(BaseModel):
    attempts: int
    correct: int
    success_rate: float


class SubmitAnswersResponse(BaseModel):
    results: list[SubmitAnswerResult]
    summary: SubmitAnswersSummary
    success_rate_by_difficulty: dict[Literal["easy", "medium", "hard"], SuccessRateStats]


class SuccessRateResponse(BaseModel):
    success_rate_by_difficulty: dict[Literal["easy", "medium", "hard"], SuccessRateStats]


QUESTION_STORE: dict[str, InternalQuestionItem] = {}
QUESTION_STORE_LOCK = Lock()
SUCCESS_RATE_STORE: dict[Literal["easy", "medium", "hard"], dict[str, int]] = {
    "easy": {"attempts": 0, "correct": 0},
    "medium": {"attempts": 0, "correct": 0},
    "hard": {"attempts": 0, "correct": 0},
}


def _build_success_rate_snapshot() -> dict[Literal["easy", "medium", "hard"], SuccessRateStats]:
    snapshot: dict[Literal["easy", "medium", "hard"], SuccessRateStats] = {}
    for difficulty, counts in SUCCESS_RATE_STORE.items():
        attempts = counts["attempts"]
        correct = counts["correct"]
        success_rate = round((correct / attempts) * 100, 2) if attempts else 0.0
        snapshot[difficulty] = SuccessRateStats(
            attempts=attempts,
            correct=correct,
            success_rate=success_rate,
        )
    return snapshot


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
) -> list[QuestionItem]:
    settings: Settings = get_settings()
    normalized_learning_area = (learning_area or "").strip() or settings.default_learning_area
    requested_count = count if count is not None else settings.default_count
    clamped_count = min(requested_count, settings.max_count)

    try:
        generated_questions: list[dict[str, Any]] = generate_questions(
            learning_area=normalized_learning_area,
            count=clamped_count,
            difficulty=difficulty,
            settings=settings,
        )
        internal_items: list[InternalQuestionItem] = [
            InternalQuestionItem.model_validate(item)
            for item in generated_questions
        ]

        question_items: list[QuestionItem] = []
        with QUESTION_STORE_LOCK:
            for item in internal_items:
                question_id = uuid4().hex
                QUESTION_STORE[question_id] = item
                question_items.append(
                    QuestionItem(
                        question_id=question_id,
                        question=item.question,
                        difficulty=item.difficulty,
                        options=item.options,
                    )
                )

        return question_items
    except Exception as exc:
        if settings.debug_errors:
            trace = traceback.format_exc()
            detail = f"OpenAI request failed: {exc}\n{trace}"
        else:
            detail = "OpenAI request failed."
        raise HTTPException(status_code=502, detail=detail) from exc


@app.post("/answers", response_model=SubmitAnswersResponse)
def submit_answers(payload: SubmitAnswersRequest) -> SubmitAnswersResponse:
    question_ids = [item.question_id for item in payload.answers]
    if len(question_ids) != len(set(question_ids)):
        raise HTTPException(status_code=400, detail="Duplicate question_id values are not allowed.")

    with QUESTION_STORE_LOCK:
        missing_question_ids = [question_id for question_id in question_ids if question_id not in QUESTION_STORE]
        if missing_question_ids:
            raise HTTPException(
                status_code=404,
                detail=f"Unknown question_id values: {', '.join(missing_question_ids)}",
            )

        results: list[SubmitAnswerResult] = []
        correct_count = 0

        for answer in payload.answers:
            stored_item = QUESTION_STORE[answer.question_id]
            is_correct = answer.selected_option_key == stored_item.correct_option_key
            if is_correct:
                correct_count += 1

            SUCCESS_RATE_STORE[stored_item.difficulty]["attempts"] += 1
            if is_correct:
                SUCCESS_RATE_STORE[stored_item.difficulty]["correct"] += 1

            results.append(
                SubmitAnswerResult(
                    question_id=answer.question_id,
                    difficulty=stored_item.difficulty,
                    selected_option_key=answer.selected_option_key,
                    correct_option_key=stored_item.correct_option_key,
                    is_correct=is_correct,
                    solution_steps=stored_item.solution_steps,
                )
            )

        total_count = len(payload.answers)
        summary = SubmitAnswersSummary(
            total=total_count,
            correct=correct_count,
            incorrect=total_count - correct_count,
            score_percent=round((correct_count / total_count) * 100, 2),
        )
        success_rate_by_difficulty = _build_success_rate_snapshot()

    return SubmitAnswersResponse(
        results=results,
        summary=summary,
        success_rate_by_difficulty=success_rate_by_difficulty,
    )


@app.get("/stats/success-rate", response_model=SuccessRateResponse)
def get_success_rate() -> SuccessRateResponse:
    with QUESTION_STORE_LOCK:
        success_rate_by_difficulty = _build_success_rate_snapshot()
    return SuccessRateResponse(success_rate_by_difficulty=success_rate_by_difficulty)

