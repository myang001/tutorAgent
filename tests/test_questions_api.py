from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.storage import clear_all, ensure_initialized


client = TestClient(app)
TEST_SQLITE_PATH = "data/test_questions_api.sqlite3"


def _clear_store() -> None:
    ensure_initialized(TEST_SQLITE_PATH)
    clear_all(TEST_SQLITE_PATH)


def _mcq_item(index: int, difficulty: str = "medium") -> dict[str, object]:
    return {
        "question": f"Q{index}",
        "difficulty": difficulty,
        "options": ["Option A", "Option B", "Option C", "Option D"],
        "correct_option_key": "B",
        "correct_answer_text": "Option B",
        "solution_steps": ["Step 1", "Step 2"],
    }


def test_questions_defaults_and_clamp(monkeypatch):
    _clear_store()
    captured = {}

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        settings: Settings,
    ) -> list[dict[str, object]]:
        captured["learning_area"] = learning_area
        captured["count"] = count
        captured["difficulty"] = difficulty
        return [_mcq_item(i, "medium") for i in range(1, count + 1)]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(
            OPENAI_API_KEY="test-key",
            OPENAI_JUDGE_MODEL="gpt-4.1",
            SQLITE_PATH=TEST_SQLITE_PATH,
        ),
    )

    response = client.get("/questions", params={"learning_area": "   ", "count": 100})

    assert response.status_code == 200
    assert captured["learning_area"] == "general"
    assert captured["count"] == 10
    assert captured["difficulty"] is None
    payload = response.json()
    assert isinstance(payload, list)
    assert all("question_id" in item and "question" in item and "difficulty" in item for item in payload)
    assert all("options" in item and len(item["options"]) == 4 for item in payload)
    assert all("correct_answer_text" in item for item in payload)
    assert all("correct_option_key" not in item for item in payload)
    assert all("solution_steps" not in item for item in payload)

    assert len(payload) == 10


def test_questions_uses_default_count_when_missing(monkeypatch):
    _clear_store()
    captured = {}

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        settings: Settings,
    ) -> list[dict[str, object]]:
        captured["learning_area"] = learning_area
        captured["count"] = count
        captured["difficulty"] = difficulty
        return [_mcq_item(i, "easy") for i in range(1, count + 1)]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(
            OPENAI_API_KEY="test-key",
            OPENAI_JUDGE_MODEL="gpt-4.1",
            SQLITE_PATH=TEST_SQLITE_PATH,
        ),
    )

    response = client.get("/questions")

    assert response.status_code == 200
    assert captured["learning_area"] == "general"
    assert captured["count"] == 5
    assert captured["difficulty"] is None
    assert len(response.json()) == 5


def test_questions_excludes_server_only_fields(monkeypatch):
    _clear_store()

    captured = {}

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        settings: Settings,
    ) -> list[dict[str, object]]:
        captured["called"] = True
        return [_mcq_item(1, "easy")]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(
            OPENAI_API_KEY="test-key",
            OPENAI_JUDGE_MODEL="gpt-4.1",
            SQLITE_PATH=TEST_SQLITE_PATH,
        ),
    )

    response = client.get("/questions", params={"count": 1})

    assert response.status_code == 200
    assert captured["called"] is True
    item = response.json()[0]
    assert set(item.keys()) == {"question_id", "question", "difficulty", "options", "correct_answer_text"}


def test_questions_passes_difficulty(monkeypatch):
    _clear_store()
    captured = {}

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        settings: Settings,
    ) -> list[dict[str, object]]:
        captured["difficulty"] = difficulty
        return [_mcq_item(1, difficulty or "medium")]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(
            OPENAI_API_KEY="test-key",
            OPENAI_JUDGE_MODEL="gpt-4.1",
            SQLITE_PATH=TEST_SQLITE_PATH,
        ),
    )

    response = client.get("/questions", params={"difficulty": "hard", "count": 1})

    assert response.status_code == 200
    assert captured["difficulty"] == "hard"
    assert response.json()[0]["difficulty"] == "hard"


def test_questions_returns_502_with_trace_when_debug_enabled(monkeypatch):
    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        settings: Settings,
    ) -> list[dict[str, object]]:
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(
            OPENAI_API_KEY="test-key",
            OPENAI_JUDGE_MODEL="gpt-4.1",
            DEBUG_ERRORS=True,
            SQLITE_PATH=TEST_SQLITE_PATH,
        ),
    )

    response = client.get("/questions", params={"learning_area": "algebra", "count": 2})

    assert response.status_code == 502
    assert "provider unavailable" in response.json()["detail"]
    assert "Traceback" in response.json()["detail"]


def test_submit_answers_grades_and_updates_success_rate(monkeypatch):
    _clear_store()

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        settings: Settings,
    ) -> list[dict[str, object]]:
        return [
            _mcq_item(1, "easy"),
            _mcq_item(2, "hard"),
        ]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(
            OPENAI_API_KEY="test-key",
            OPENAI_JUDGE_MODEL="gpt-4.1",
            SQLITE_PATH=TEST_SQLITE_PATH,
        ),
    )

    generated_response = client.get("/questions", params={"count": 2})
    assert generated_response.status_code == 200
    generated_items = generated_response.json()

    submit_response = client.post(
        "/answers",
        json={
            "answers": [
                {"question_id": generated_items[0]["question_id"], "selected_option_key": "B"},
                {"question_id": generated_items[1]["question_id"], "selected_option_key": "A"},
            ]
        },
    )

    assert submit_response.status_code == 200
    payload = submit_response.json()
    assert payload["summary"] == {
        "total": 2,
        "correct": 1,
        "incorrect": 1,
        "score_percent": 50.0,
    }
    assert len(payload["results"]) == 2
    assert payload["results"][0]["is_correct"] is True
    assert payload["results"][1]["is_correct"] is False
    assert payload["success_rate_by_difficulty"]["easy"] == {
        "attempts": 1,
        "correct": 1,
        "success_rate": 100.0,
    }
    assert payload["success_rate_by_difficulty"]["hard"] == {
        "attempts": 1,
        "correct": 0,
        "success_rate": 0.0,
    }

    stats_response = client.get("/stats/success-rate")
    assert stats_response.status_code == 200
    stats_payload = stats_response.json()
    assert stats_payload["success_rate_by_difficulty"]["easy"]["attempts"] == 1
    assert stats_payload["success_rate_by_difficulty"]["hard"]["attempts"] == 1
    assert stats_payload["summary"] == {
        "total_questions_answered": 2,
        "success_rate": 50.0,
    }
    assert stats_payload["details_by_learning_area"]["general"]["easy"] == {
        "attempts": 1,
        "correct": 1,
        "success_rate": 100.0,
    }
    assert stats_payload["details_by_learning_area"]["general"]["hard"] == {
        "attempts": 1,
        "correct": 0,
        "success_rate": 0.0,
    }


def test_submit_answers_rejects_duplicate_question_ids(monkeypatch):
    _clear_store()

    monkeypatch.setattr("app.main.generate_questions", lambda learning_area, count, difficulty, settings: [_mcq_item(1)])
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(
            OPENAI_API_KEY="test-key",
            OPENAI_JUDGE_MODEL="gpt-4.1",
            SQLITE_PATH=TEST_SQLITE_PATH,
        ),
    )

    generated_response = client.get("/questions", params={"count": 1})
    assert generated_response.status_code == 200
    question_id = generated_response.json()[0]["question_id"]

    response = client.post(
        "/answers",
        json={
            "answers": [
                {"question_id": question_id, "selected_option_key": "A"},
                {"question_id": question_id, "selected_option_key": "B"},
            ]
        },
    )

    assert response.status_code == 400
    assert "Duplicate question_id" in response.json()["detail"]


def test_submit_answers_rejects_unknown_question_id():
    _clear_store()

    response = client.post(
        "/answers",
        json={"answers": [{"question_id": "missing-id", "selected_option_key": "A"}]},
    )

    assert response.status_code == 404
    assert "Unknown question_id" in response.json()["detail"]


