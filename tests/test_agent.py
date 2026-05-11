import pytest

from app.agent import _parse_questions


def test_parse_questions_accepts_single_correct_answer_mapping() -> None:
    raw_text = """
    [
      {
        "question": "Q1",
        "difficulty": "medium",
        "options": ["2", "3", "4", "5"],
        "correct_option_key": "C",
        "correct_answer_text": "4",
        "solution_steps": ["Step 1"]
      }
    ]
    """.strip()

    parsed = _parse_questions(raw_text, requested_difficulty=None)

    assert len(parsed) == 1
    assert parsed[0]["correct_option_key"] == "C"
    assert parsed[0]["options"][2] == "4"


def test_parse_questions_rejects_duplicate_options() -> None:
    raw_text = """
    [
      {
        "question": "Q1",
        "difficulty": "easy",
        "options": ["4", "4", "5", "6"],
        "correct_option_key": "A",
        "correct_answer_text": "4",
        "solution_steps": ["Step 1"]
      }
    ]
    """.strip()

    with pytest.raises(ValueError, match="options"):
        _parse_questions(raw_text, requested_difficulty=None)


def test_parse_questions_rejects_mismatched_key_and_answer_text() -> None:
    raw_text = """
    [
      {
        "question": "Q1",
        "difficulty": "hard",
        "options": ["10", "12", "14", "16"],
        "correct_option_key": "B",
        "correct_answer_text": "14",
        "solution_steps": ["Step 1"]
      }
    ]
    """.strip()

    with pytest.raises(ValueError, match="correct_option_key"):
        _parse_questions(raw_text, requested_difficulty=None)

