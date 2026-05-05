from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_root_serves_ui_page():
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Generate problem-solving questions" in response.text
    assert "learning-area" in response.text
    assert "difficulty" in response.text


def test_static_assets_are_available():
    css_response = client.get("/static/styles.css")
    js_response = client.get("/static/app.js")

    assert css_response.status_code == 200
    assert "background" in css_response.text
    assert js_response.status_code == 200
    assert "fetchQuestions" in js_response.text

