import logging
import traceback
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import iterate_in_threadpool
from starlette.responses import Response

from app.agent import generate_questions
from app.config import (
    Settings,
    get_cors_allow_headers,
    get_cors_allow_methods,
    get_cors_allow_origins,
    get_settings,
)
from app.storage import (
    ensure_initialized,
    get_details_by_learning_area,
    get_metrics_summary,
    get_questions_by_ids,
    get_success_rate_by_difficulty,
    insert_answer_attempts,
    insert_questions,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger("app.api")

app = FastAPI(title="NSW Year 8 Maths Question Agent API", version="0.1.0")
static_dir = Path(__file__).resolve().parent / "static"

cors_settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_allow_origins(cors_settings),
    allow_credentials=cors_settings.cors_allow_credentials,
    allow_methods=get_cors_allow_methods(cors_settings),
    allow_headers=get_cors_allow_headers(cors_settings),
)

app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.middleware("http")
async def log_http_requests(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Log request and response details for API endpoints.

    Args:
        request: Incoming HTTP request.
        call_next: FastAPI middleware callback.

    Returns:
        Response: Outgoing HTTP response.
    """
    api_paths = ("/health", "/questions", "/answers", "/stats/")
    if not request.url.path.startswith(api_paths):
        return await call_next(request)

    request_params = dict(request.query_params)
    request_body_bytes = await request.body()
    request_body = _decode_bytes(request_body_bytes)
    logger.info("request_params=%s request_body=%s", request_params, request_body)

    try:
        response = await call_next(request)
    except Exception:
        logger.info("response_headers=%s response_body=%s", {}, "")
        raise

    response_headers = dict(response.headers)
    response_body_bytes = await _extract_response_body_bytes(response=response)
    response_body = _decode_bytes(response_body_bytes)
    logger.info("response_headers=%s response_body=%s", response_headers, response_body)
    return response


class QuestionItem(BaseModel):
    question_id: str
    question: str
    difficulty: Literal["easy", "medium", "hard"]
    options: list[str]
    correct_answer_text: str


class InternalQuestionItem(BaseModel):
    question: str
    learning_area: str = "general"
    difficulty: Literal["easy", "medium", "hard"]
    options: list[str]
    correct_option_key: Literal["A", "B", "C", "D"]
    correct_answer_text: str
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


def _decode_bytes(value: bytes | None) -> str:
    """Decode bytes into UTF-8 text safely.

    Args:
        value: Optional bytes payload.

    Returns:
        str: Decoded text or an empty string when no payload is provided.
    """
    return value.decode("utf-8", errors="replace") if value else ""


async def _extract_response_body_bytes(response: Response) -> bytes | None:
    """Read response body bytes without consuming streamed responses.

    Args:
        response: Response from downstream middleware/handler.

    Returns:
        bytes | None: Raw response body bytes.
    """
    response_body_bytes = getattr(response, "body", None)
    if (response_body_bytes is not None and response_body_bytes != b"") or not hasattr(response, "body_iterator"):
        return response_body_bytes

    response_chunks = [chunk async for chunk in response.body_iterator]
    response.body_iterator = iterate_in_threadpool(iter(response_chunks))
    return b"".join(
        chunk if isinstance(chunk, bytes) else str(chunk).encode("utf-8", errors="replace")
        for chunk in response_chunks
    )


def _to_success_rate_stats(raw_stats: dict[str, Any]) -> SuccessRateStats:
    """Convert raw success-rate values from storage into a typed response model.

    Args:
        raw_stats: Raw stats mapping from storage.

    Returns:
        SuccessRateStats: Typed stats model.
    """
    return SuccessRateStats(
        attempts=int(raw_stats["attempts"]),
        correct=int(raw_stats["correct"]),
        success_rate=float(raw_stats["success_rate"]),
    )


def _build_success_rate_by_difficulty(
    raw_stats: dict[str, dict[str, Any]],
) -> dict[Literal["easy", "medium", "hard"], SuccessRateStats]:
    """Build per-difficulty success-rate response payload.

    Args:
        raw_stats: Storage output keyed by difficulty.

    Returns:
        dict[Literal["easy", "medium", "hard"], SuccessRateStats]: Parsed stats payload.
    """
    return {
        difficulty: _to_success_rate_stats(stats)
        for difficulty, stats in raw_stats.items()
    }


def _db_path() -> str:
    """Return the active SQLite path after ensuring schema initialization.

    Returns:
        str: Initialized SQLite path.
    """
    settings = get_settings()
    ensure_initialized(settings.sqlite_path)
    return settings.sqlite_path


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    """Serve the single-page application entry point.

    Returns:
        FileResponse: Static index HTML file.
    """
    return FileResponse(static_dir / "index.html")


@app.get("/health")
async def health() -> dict[str, object]:
    """Return API and database health information.

    Returns:
        dict[str, object]: Health payload with DB initialization status.
    """
    settings = get_settings()
    db_info: dict[str, object] = {
        "path": settings.sqlite_path,
        "initialized": False,
    }

    try:
        ensure_initialized(settings.sqlite_path)
        db_info["initialized"] = True
    except Exception as exc:
        db_info["error"] = str(exc)

    return {
        "status": "ok",
        "db": db_info,
    }



@app.get(
    "/questions",
    responses={502: {"model": ErrorResponse, "description": "OpenAI provider failure"}},
    response_model_exclude_none=True,
)
async def get_questions(
    learning_area: Annotated[str | None, Query(description="Math learning area")] = None,
    count: Annotated[int | None, Query(ge=1, description="Requested question count")] = None,
    difficulty: Annotated[
        Literal["easy", "medium", "hard"] | None,
        Query(description="Optional question difficulty: easy, medium, or hard"),
    ] = None,
) -> list[QuestionItem]:
    """Generate and persist question records, then return public question payloads.

    Args:
        learning_area: Optional curriculum learning area.
        count: Optional requested question count.
        difficulty: Optional difficulty filter.

    Returns:
        list[QuestionItem]: Generated question items with IDs.

    Raises:
        HTTPException: Raised with 502 when generation or validation fails.
    """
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
        records_to_insert: list[dict[str, object]] = []
        for item in internal_items:
            question_id = uuid4().hex
            question_items.append(
                QuestionItem(
                    question_id=question_id,
                    question=item.question,
                    difficulty=item.difficulty,
                    options=item.options,
                    correct_answer_text=item.correct_answer_text,
                )
            )
            records_to_insert.append(
                {
                    "question_id": question_id,
                    "learning_area": normalized_learning_area,
                    "question": item.question,
                    "difficulty": item.difficulty,
                    "options": item.options,
                    "correct_option_key": item.correct_option_key,
                    "solution_steps": item.solution_steps,
                }
            )

        insert_questions(_db_path(), records_to_insert)
        return question_items
    except Exception as exc:
        if settings.debug_errors:
            trace = traceback.format_exc()
            detail = f"OpenAI request failed: {exc}\n{trace}"
        else:
            detail = "OpenAI request failed."
        raise HTTPException(status_code=502, detail=detail) from exc


@app.post("/answers")
async def submit_answers(payload: SubmitAnswersRequest) -> SubmitAnswersResponse:
    """Validate submitted answers and return marking results and summary stats.

    Args:
        payload: User answer submission payload.

    Returns:
        SubmitAnswersResponse: Marking outcome and success-rate aggregates.

    Raises:
        HTTPException: Raised for duplicate IDs or unknown question IDs.
    """
    question_ids = [item.question_id for item in payload.answers]

    if len(question_ids) != len(set(question_ids)):
        raise HTTPException(status_code=400, detail="Duplicate question_id values are not allowed.")

    stored_items = get_questions_by_ids(_db_path(), question_ids)
    missing_question_ids = [question_id for question_id in question_ids if question_id not in stored_items]
    if missing_question_ids:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown question_id values: {', '.join(missing_question_ids)}",
        )

    results: list[SubmitAnswerResult] = []
    attempts_to_insert: list[dict[str, object]] = []
    correct_count = 0

    for answer in payload.answers:
        stored_item = stored_items[answer.question_id]
        is_correct = answer.selected_option_key == stored_item["correct_option_key"]
        if is_correct:
            correct_count += 1

        attempts_to_insert.append(
            {
                "question_id": answer.question_id,
                "learning_area": stored_item["learning_area"],
                "difficulty": stored_item["difficulty"],
                "selected_option_key": answer.selected_option_key,
                "is_correct": is_correct,
            }
        )

        results.append(
            SubmitAnswerResult(
                question_id=answer.question_id,
                difficulty=stored_item["difficulty"],
                selected_option_key=answer.selected_option_key,
                correct_option_key=stored_item["correct_option_key"],
                is_correct=is_correct,
                solution_steps=list(stored_item["solution_steps"]),
            )
        )

    insert_answer_attempts(_db_path(), attempts_to_insert)
    total_count = len(payload.answers)
    summary = SubmitAnswersSummary(
        total=total_count,
        correct=correct_count,
        incorrect=total_count - correct_count,
        score_percent=round((correct_count / total_count) * 100, 2),
    )
    success_rate_raw = get_success_rate_by_difficulty(_db_path())
    success_rate_by_difficulty = _build_success_rate_by_difficulty(raw_stats=success_rate_raw)

    return SubmitAnswersResponse(
        results=results,
        summary=summary,
        success_rate_by_difficulty=success_rate_by_difficulty,
    )


# noinspection PyTypeChecker
@app.get("/stats/success-rate")
async def get_success_rate() -> SuccessRateResponse:
    """Return global and per-learning-area success-rate metrics.

    Returns:
        SuccessRateResponse: Aggregated success-rate metrics.
    """
    success_rate_raw = get_success_rate_by_difficulty(_db_path())
    success_rate_by_difficulty = _build_success_rate_by_difficulty(raw_stats=success_rate_raw)

    summary_raw = get_metrics_summary(_db_path())
    summary = MetricsSummary(
        total_questions_answered=int(summary_raw["total_questions_answered"]),
        success_rate=float(summary_raw["success_rate"]),
    )

    details_raw = get_details_by_learning_area(_db_path())
    details_by_learning_area: dict[str, dict[Literal["easy", "medium", "hard"], SuccessRateStats]] = {}
    for learning_area, difficulty_stats in details_raw.items():
        details_by_learning_area[learning_area] = {
            difficulty: _to_success_rate_stats(stats)
            for difficulty, stats in difficulty_stats.items()
        }

    return SuccessRateResponse(
        success_rate_by_difficulty=success_rate_by_difficulty,
        summary=summary,
        details_by_learning_area=details_by_learning_area,
    )

