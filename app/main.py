import logging
import traceback
from pathlib import Path
from threading import Lock
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import iterate_in_threadpool

from app.agent import generate_questions
from app.config import Settings, get_settings

app = FastAPI(title="NSW Year 8 Maths Question Agent API", version="0.1.0")
static_dir = Path(__file__).resolve().parent / "static"

logger = logging.getLogger("app.api")
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.middleware("http")
async def log_http_requests(request: Request, call_next):
    api_paths = ("/health", "/questions", "/answers", "/stats/")
    if not request.url.path.startswith(api_paths):
        return await call_next(request)

    request_params = dict(request.query_params)
    request_body_bytes = await request.body()
    request_body = request_body_bytes.decode("utf-8", errors="replace") if request_body_bytes else ""
    logger.info("request_params=%s request_body=%s", request_params, request_body)

    try:
        response = await call_next(request)
    except Exception:
        logger.info("response_headers=%s response_body=%s", {}, "")
        raise

    response_headers = dict(response.headers)
    response_body_bytes = getattr(response, "body", None)

    if (response_body_bytes is None or response_body_bytes == b"") and hasattr(response, "body_iterator"):
        response_chunks = [chunk async for chunk in response.body_iterator]
        response_body_bytes = b"".join(
            chunk if isinstance(chunk, bytes) else str(chunk).encode("utf-8", errors="replace")
            for chunk in response_chunks
        )
        response.body_iterator = iterate_in_threadpool(iter(response_chunks))

    response_body = response_body_bytes.decode("utf-8", errors="replace") if response_body_bytes else ""
    logger.info("response_headers=%s response_body=%s", response_headers, response_body)
    return response


class QuestionItem(BaseModel):
    question_id: str
    question: str
    difficulty: Literal["easy", "medium", "hard"]
    options: list[str]


class InternalQuestionItem(BaseModel):
    question: str
    learning_area: str = "general"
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


class MetricsSummary(BaseModel):
    total_questions_answered: int
    success_rate: float


class SubmitAnswersResponse(BaseModel):
    results: list[SubmitAnswerResult]
    summary: SubmitAnswersSummary
    success_rate_by_difficulty: dict[Literal["easy", "medium", "hard"], SuccessRateStats]


class SuccessRateResponse(BaseModel):
    success_rate_by_difficulty: dict[Literal["easy", "medium", "hard"], SuccessRateStats]
    summary: MetricsSummary
    details_by_learning_area: dict[str, dict[Literal["easy", "medium", "hard"], SuccessRateStats]]


QUESTION_STORE: dict[str, InternalQuestionItem] = {}
QUESTION_STORE_LOCK = Lock()
SUCCESS_RATE_STORE: dict[Literal["easy", "medium", "hard"], dict[str, int]] = {
    "easy": {"attempts": 0, "correct": 0},
    "medium": {"attempts": 0, "correct": 0},
    "hard": {"attempts": 0, "correct": 0},
}
LEARNING_AREA_SUCCESS_RATE_STORE: dict[str, dict[Literal["easy", "medium", "hard"], dict[str, int]]] = {}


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


def _build_metrics_summary() -> MetricsSummary:
    total_questions_answered = sum(item["attempts"] for item in SUCCESS_RATE_STORE.values())
    total_correct = sum(item["correct"] for item in SUCCESS_RATE_STORE.values())
    success_rate = round((total_correct / total_questions_answered) * 100, 2) if total_questions_answered else 0.0
    return MetricsSummary(total_questions_answered=total_questions_answered, success_rate=success_rate)


def _build_learning_area_success_rate_snapshot() -> dict[str, dict[Literal["easy", "medium", "hard"], SuccessRateStats]]:
    snapshot: dict[str, dict[Literal["easy", "medium", "hard"], SuccessRateStats]] = {}
    for learning_area, difficulty_store in LEARNING_AREA_SUCCESS_RATE_STORE.items():
        snapshot[learning_area] = {}
        for difficulty, counts in difficulty_store.items():
            attempts = counts["attempts"]
            correct = counts["correct"]
            success_rate = round((correct / attempts) * 100, 2) if attempts else 0.0
            snapshot[learning_area][difficulty] = SuccessRateStats(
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
                QUESTION_STORE[question_id] = item.model_copy(update={"learning_area": normalized_learning_area})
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

            learning_area_store = LEARNING_AREA_SUCCESS_RATE_STORE.setdefault(
                stored_item.learning_area,
                {
                    "easy": {"attempts": 0, "correct": 0},
                    "medium": {"attempts": 0, "correct": 0},
                    "hard": {"attempts": 0, "correct": 0},
                },
            )
            learning_area_store[stored_item.difficulty]["attempts"] += 1
            if is_correct:
                learning_area_store[stored_item.difficulty]["correct"] += 1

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
        summary = _build_metrics_summary()
        details_by_learning_area = _build_learning_area_success_rate_snapshot()
    return SuccessRateResponse(
        success_rate_by_difficulty=success_rate_by_difficulty,
        summary=summary,
        details_by_learning_area=details_by_learning_area,
    )

