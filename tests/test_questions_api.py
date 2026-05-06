from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app


client = TestClient(app)


def test_questions_defaults_and_clamp(monkeypatch):
    captured = {}

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        show_solution: bool,
        settings: Settings,
    ) -> list[dict[str, object]]:
        captured["learning_area"] = learning_area
        captured["count"] = count
        captured["difficulty"] = difficulty
        captured["show_solution"] = show_solution
        return [
            {
                "question": f"Q{i}",
                "difficulty": "medium",
                "solution_steps": ["Step 1", "Step 2"],
            }
            for i in range(1, count + 1)
        ]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(OPENAI_API_KEY="test-key", DEFAULT_SHOW_SOLUTION=True),
    )

    response = client.get("/questions", params={"learning_area": "   ", "count": 100})

    assert response.status_code == 200
    assert captured["learning_area"] == "general"
    assert captured["count"] == 10
    assert captured["difficulty"] is None
    assert captured["show_solution"] is True
    assert isinstance(response.json(), list)
    assert all("question" in item and "difficulty" in item for item in response.json())
    assert all("solution_steps" in item for item in response.json())


def test_questions_uses_default_count_when_missing(monkeypatch):
    captured = {}

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        show_solution: bool,
        settings: Settings,
    ) -> list[dict[str, object]]:
        captured["learning_area"] = learning_area
        captured["count"] = count
        captured["difficulty"] = difficulty
        captured["show_solution"] = show_solution
        return [
            {
                "question": f"Q{i}",
                "difficulty": "easy",
                "solution_steps": ["Step 1"],
            }
            for i in range(1, count + 1)
        ]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(OPENAI_API_KEY="test-key", DEFAULT_SHOW_SOLUTION=True),
    )

    response = client.get("/questions")

    assert response.status_code == 200
    assert captured["learning_area"] == "general"
    assert captured["count"] == 5
    assert captured["difficulty"] is None
    assert captured["show_solution"] is True


def test_questions_uses_env_default_show_solution_when_missing(monkeypatch):
    captured = {}

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        show_solution: bool,
        settings: Settings,
    ) -> list[dict[str, object]]:
        captured["show_solution"] = show_solution
        return [{"question": "Q1", "difficulty": "easy"}]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(OPENAI_API_KEY="test-key", DEFAULT_SHOW_SOLUTION=False),
    )

    response = client.get("/questions", params={"count": 1})

    assert response.status_code == 200
    assert captured["show_solution"] is False
    assert "solution_steps" not in response.json()[0]


def test_questions_ignores_show_solution_query_param_and_uses_config(monkeypatch):
    captured = {}

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        show_solution: bool,
        settings: Settings,
    ) -> list[dict[str, object]]:
        captured["show_solution"] = show_solution
        return [{"question": "Q1", "difficulty": "medium"}]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(OPENAI_API_KEY="test-key", DEFAULT_SHOW_SOLUTION=False),
    )

    response = client.get("/questions", params={"show_solution": "true", "count": 1})

    assert response.status_code == 200
    assert captured["show_solution"] is False
    assert "solution_steps" not in response.json()[0]


def test_questions_passes_difficulty(monkeypatch):
    captured = {}

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        show_solution: bool,
        settings: Settings,
    ) -> list[dict[str, object]]:
        captured["difficulty"] = difficulty
        captured["show_solution"] = show_solution
        return [
            {
                "question": "Q1",
                "difficulty": difficulty or "medium",
                "solution_steps": ["Step 1"],
            }
        ]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(OPENAI_API_KEY="test-key", DEFAULT_SHOW_SOLUTION=True),
    )

    response = client.get("/questions", params={"difficulty": "hard", "count": 1})

    assert response.status_code == 200
    assert captured["difficulty"] == "hard"
    assert captured["show_solution"] is True
    assert response.json()[0]["difficulty"] == "hard"


def test_questions_returns_502_with_trace_when_debug_enabled(monkeypatch):
    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        show_solution: bool,
        settings: Settings,
    ) -> list[dict[str, object]]:
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(OPENAI_API_KEY="test-key", DEBUG_ERRORS=True),
    )

    response = client.get("/questions", params={"learning_area": "algebra", "count": 2})

    assert response.status_code == 502
    assert "provider unavailable" in response.json()["detail"]
    assert "Traceback" in response.json()["detail"]

