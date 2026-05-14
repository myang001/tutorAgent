import sqlite3
from pathlib import Path

import pytest

from app.storage import ensure_initialized, insert_questions


def test_ensure_initialized_backfills_question_md5_for_existing_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.sqlite3"

    # Simulate a legacy database without the question_md5 column.
    connection = sqlite3.connect(db_path)
    connection.executescript(
        """
        CREATE TABLE questions (
            question_id TEXT PRIMARY KEY,
            learning_area TEXT NOT NULL,
            question TEXT NOT NULL,
            difficulty TEXT NOT NULL,
            options_json TEXT NOT NULL,
            correct_option_key TEXT NOT NULL,
            solution_steps_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO questions (
            question_id,
            learning_area,
            question,
            difficulty,
            options_json,
            correct_option_key,
            solution_steps_json
        ) VALUES (
            'legacy-1',
            'general',
            'What is 3 + 4?',
            'easy',
            '["6","7","8","9"]',
            'B',
            '["3 + 4 = 7"]'
        );
        """
    )
    connection.commit()
    connection.close()

    ensure_initialized(str(db_path))

    connection = sqlite3.connect(db_path)
    row = connection.execute(
        "SELECT question_md5 FROM questions WHERE question_id = 'legacy-1'"
    ).fetchone()
    connection.close()

    assert row is not None
    assert isinstance(row[0], str)
    assert len(row[0]) == 32


def test_insert_questions_sets_question_md5(tmp_path: Path) -> None:
    db_path = tmp_path / "insert.sqlite3"

    ensure_initialized(str(db_path))
    insert_questions(
        str(db_path),
        [
            {
                "question_id": "q-1",
                "learning_area": "general",
                "question": "A shop sells 2 apples at $3 each. Total?",
                "difficulty": "easy",
                "options": ["$3", "$5", "$6", "$7"],
                "correct_option_key": "C",
                "solution_steps": ["2 x 3 = 6"],
            }
        ],
    )

    connection = sqlite3.connect(db_path)
    row = connection.execute("SELECT question_md5 FROM questions WHERE question_id = 'q-1'").fetchone()
    connection.close()

    assert row is not None
    assert isinstance(row[0], str)
    assert len(row[0]) == 32


def test_ensure_initialized_removes_legacy_md5_duplicates(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy-dupes.sqlite3"

    connection = sqlite3.connect(db_path)
    connection.executescript(
        """
        CREATE TABLE questions (
            question_id TEXT PRIMARY KEY,
            learning_area TEXT NOT NULL,
            question TEXT NOT NULL,
            question_md5 TEXT,
            difficulty TEXT NOT NULL,
            options_json TEXT NOT NULL,
            correct_option_key TEXT NOT NULL,
            solution_steps_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO questions (
            question_id,
            learning_area,
            question,
            question_md5,
            difficulty,
            options_json,
            correct_option_key,
            solution_steps_json
        ) VALUES
        ('dup-1', 'general', 'What is 3 + 4?', NULL, 'easy', '["6","7","8","9"]', 'B', '["3 + 4 = 7"]'),
        ('dup-2', 'general', 'What is 3 + 4?', NULL, 'easy', '["6","7","8","9"]', 'B', '["3 + 4 = 7"]');
        """
    )
    connection.commit()
    connection.close()

    ensure_initialized(str(db_path))

    connection = sqlite3.connect(db_path)
    count = connection.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    connection.close()

    assert count == 1


def test_insert_questions_enforces_scoped_unique_md5(tmp_path: Path) -> None:
    db_path = tmp_path / "unique-md5.sqlite3"
    ensure_initialized(str(db_path))

    first_record = {
        "question_id": "q-1",
        "learning_area": "general",
        "question": "What is 20% of 50?",
        "difficulty": "easy",
        "options": ["5", "10", "15", "20"],
        "correct_option_key": "B",
        "solution_steps": ["20% of 50 = 10"],
    }
    duplicate_record = {
        "question_id": "q-2",
        "learning_area": "general",
        "question": "What is 20% of 50?",
        "difficulty": "easy",
        "options": ["5", "10", "15", "20"],
        "correct_option_key": "B",
        "solution_steps": ["20% of 50 = 10"],
    }

    insert_questions(str(db_path), [first_record])
    with pytest.raises(sqlite3.IntegrityError):
        insert_questions(str(db_path), [duplicate_record])


