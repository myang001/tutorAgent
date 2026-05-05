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
        settings: Settings,
    ) -> list[dict[str, str]]:
        captured["learning_area"] = learning_area
        captured["count"] = count
        captured["difficulty"] = difficulty
        return [{"question": f"Q{i}", "difficulty": "medium"} for i in range(1, count + 1)]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr("app.main.get_settings", lambda: Settings(OPENAI_API_KEY="test-key"))

    response = client.get("/questions", params={"learning_area": "   ", "count": 100})

    assert response.status_code == 200
    assert captured["learning_area"] == "general"
    assert captured["count"] == 10
    assert captured["difficulty"] is None
    assert isinstance(response.json(), list)
    assert all("question" in item and "difficulty" in item for item in response.json())


def test_questions_uses_default_count_when_missing(monkeypatch):
    captured = {}

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        settings: Settings,
    ) -> list[dict[str, str]]:
        captured["learning_area"] = learning_area
        captured["count"] = count
        captured["difficulty"] = difficulty
        return [{"question": f"Q{i}", "difficulty": "easy"} for i in range(1, count + 1)]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr("app.main.get_settings", lambda: Settings(OPENAI_API_KEY="test-key"))

    response = client.get("/questions")

    assert response.status_code == 200
    assert captured["learning_area"] == "general"
    assert captured["count"] == 5
    assert captured["difficulty"] is None


def test_questions_passes_difficulty(monkeypatch):
    captured = {}

    def fake_generate_questions(
        learning_area: str,
        count: int,
        difficulty: str | None,
        settings: Settings,
    ) -> list[dict[str, str]]:
        captured["difficulty"] = difficulty
        return [{"question": "Q1", "difficulty": difficulty or "medium"}]

    monkeypatch.setattr("app.main.generate_questions", fake_generate_questions)
    monkeypatch.setattr("app.main.get_settings", lambda: Settings(OPENAI_API_KEY="test-key"))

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
    ) -> list[dict[str, str]]:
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

