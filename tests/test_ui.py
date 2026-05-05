from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_root_serves_ui_page():
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Maths Question Generator" in response.text
    assert "learning-area" in response.text
    assert "difficulty" in response.text
    assert 'data-filter="all"' in response.text
    assert 'data-filter="easy"' in response.text
    assert 'data-filter="medium"' in response.text
    assert 'data-filter="hard"' in response.text
    assert 'id="download-pdf-button"' in response.text
    assert "jspdf.umd.min.js" in response.text


def test_static_assets_are_available():
    css_response = client.get("/static/styles.css")
    js_response = client.get("/static/app.js")

    assert css_response.status_code == 200
    assert ".difficulty-toggle" in css_response.text
    assert ".download-button" in css_response.text
    assert ".solution-toggle-button" in css_response.text
    assert ".solution-steps-container[hidden]" in css_response.text
    assert ".solution-steps" in css_response.text
    assert js_response.status_code == 200
    assert "handleFilterClick" in js_response.text
    assert "handleSolutionToggleClick" in js_response.text
    assert "activeDifficultyFilter" in js_response.text
    assert "downloadQuestionsPdf" in js_response.text
    assert "solution_steps" in js_response.text
    assert "aria-expanded" in js_response.text
    assert "Solution steps:" not in js_response.text

