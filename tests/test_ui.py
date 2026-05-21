from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_root_serves_ui_page():
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Maths Question Generator" in response.text
    assert "multiple-choice" in response.text
    assert "learning-area" in response.text
    assert "difficulty" in response.text
    assert 'data-filter="all"' in response.text
    assert 'data-filter="easy"' in response.text
    assert 'data-filter="medium"' in response.text
    assert 'data-filter="hard"' in response.text
    assert 'id="download-pdf-button"' in response.text
    assert 'id="submit-answers-button"' in response.text
    assert 'id="metrics-toggle-button"' in response.text
    assert 'id="metrics-refresh-button"' in response.text
    assert 'id="metrics-panel"' in response.text
    assert 'id="metrics-summary"' in response.text
    assert 'id="metrics-details"' in response.text
    assert 'id="submission-summary"' in response.text
    assert 'id="questions-loading"' in response.text
    assert 'src="/static/loading.gif"' in response.text
    assert "jspdf.umd.min.js" in response.text


def test_static_assets_are_available():
    css_response = client.get("/static/styles.css")
    js_response = client.get("/static/app.js")

    assert css_response.status_code == 200
    assert ".difficulty-toggle" in css_response.text
    assert ".download-button" in css_response.text
    assert ".submit-answers-button" in css_response.text
    assert ".metrics-toggle-button" in css_response.text
    assert ".metrics-panel" in css_response.text
    assert ".metrics-bar-track" in css_response.text
    assert ".metrics-table" in css_response.text
    assert ".questions-loading img" in css_response.text
    assert ".answer-options" in css_response.text
    assert ".answer-option" in css_response.text
    assert ".grading-result" in css_response.text
    assert js_response.status_code == 200
    assert "handleFilterClick" in js_response.text
    assert "activeDifficultyFilter" in js_response.text
    assert "downloadQuestionsPdf" in js_response.text
    assert "renderOptions" in js_response.text
    assert "submitAnswers" in js_response.text
    assert "renderMetrics" in js_response.text
    assert "toggleMetrics" in js_response.text
    assert "fetchMetrics" in js_response.text
    assert "setQuestionsLoading" in js_response.text
    assert "metrics-table" in js_response.text
    assert "solution_steps" in js_response.text


def test_api_includes_cors_headers_for_frontend_requests():
    response = client.get("/health", headers={"Origin": "http://localhost:5173"})

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "*"


