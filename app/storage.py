import json
import hashlib
import re
import sqlite3
from pathlib import Path
from threading import Lock
from typing import Literal

DIFFICULTIES: tuple[Literal["easy", "medium", "hard"], ...] = ("easy", "medium", "hard")
_INIT_LOCK = Lock()
_INITIALIZED_PATHS: set[str] = set()
_LEGACY_MD5_INDEX_NAME = "idx_questions_question_md5"
_SCOPED_UNIQUE_MD5_INDEX_NAME = "uq_questions_scope_question_md5"


def _connect(db_path: str) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    return connection


def _normalize_question_for_hash(question: str) -> str:
    normalized = question.lower().strip()
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized


def question_md5(question: str) -> str:
    normalized = _normalize_question_for_hash(question)
    return hashlib.md5(normalized.encode("utf-8")).hexdigest()


def ensure_initialized(db_path: str) -> None:
    with _INIT_LOCK:
        if db_path in _INITIALIZED_PATHS:
            return

        db_file = Path(db_path)
        db_file.parent.mkdir(parents=True, exist_ok=True)

        with _connect(db_path) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS questions (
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

                CREATE TABLE IF NOT EXISTS answer_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question_id TEXT NOT NULL,
                    learning_area TEXT NOT NULL,
                    difficulty TEXT NOT NULL,
                    selected_option_key TEXT NOT NULL,
                    is_correct INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_answer_attempts_difficulty
                    ON answer_attempts(difficulty);
                CREATE INDEX IF NOT EXISTS idx_answer_attempts_learning_area
                    ON answer_attempts(learning_area);
                """
            )

            question_columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(questions)").fetchall()
            }
            if "question_md5" not in question_columns:
                connection.execute("ALTER TABLE questions ADD COLUMN question_md5 TEXT")

            rows_to_backfill = connection.execute(
                """
                SELECT question_id, question
                FROM questions
                WHERE question_md5 IS NULL OR question_md5 = ''
                """
            ).fetchall()
            if rows_to_backfill:
                connection.executemany(
                    "UPDATE questions SET question_md5 = ? WHERE question_id = ?",
                    [
                        (question_md5(str(row["question"])), str(row["question_id"]))
                        for row in rows_to_backfill
                    ],
                )

            # Remove legacy duplicates so a scoped unique index can be created safely.
            connection.execute(
                """
                DELETE FROM questions
                WHERE question_md5 IS NOT NULL
                  AND question_md5 <> ''
                  AND rowid NOT IN (
                      SELECT MAX(rowid)
                      FROM questions
                      WHERE question_md5 IS NOT NULL
                        AND question_md5 <> ''
                      GROUP BY learning_area, difficulty, question_md5
                  )
                """
            )

            connection.execute(f"DROP INDEX IF EXISTS {_LEGACY_MD5_INDEX_NAME}")
            connection.execute(
                f"""
                CREATE UNIQUE INDEX IF NOT EXISTS {_SCOPED_UNIQUE_MD5_INDEX_NAME}
                ON questions(learning_area, difficulty, question_md5)
                WHERE question_md5 IS NOT NULL AND question_md5 <> ''
                """
            )

            connection.commit()

        _INITIALIZED_PATHS.add(db_path)


def clear_all(db_path: str) -> None:
    ensure_initialized(db_path)
    with _connect(db_path) as connection:
        connection.execute("DELETE FROM answer_attempts")
        connection.execute("DELETE FROM questions")
        connection.commit()


def insert_questions(db_path: str, records: list[dict[str, object]]) -> None:
    ensure_initialized(db_path)
    with _connect(db_path) as connection:
        connection.executemany(
            """
            INSERT INTO questions (
                question_id,
                learning_area,
                question,
                question_md5,
                difficulty,
                options_json,
                correct_option_key,
                solution_steps_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    str(record["question_id"]),
                    str(record["learning_area"]),
                    str(record["question"]),
                    str(record.get("question_md5") or question_md5(str(record["question"]))),
                    str(record["difficulty"]),
                    json.dumps(record["options"]),
                    str(record["correct_option_key"]),
                    json.dumps(record["solution_steps"]),
                )
                for record in records
            ],
        )
        connection.commit()


def get_recent_question_signatures(
    db_path: str,
    learning_area: str | None = None,
    difficulty: str | None = None,
    limit: int = 500,
) -> list[dict[str, str]]:
    ensure_initialized(db_path)
    clauses: list[str] = []
    params: list[object] = []

    if learning_area:
        clauses.append("learning_area = ?")
        params.append(learning_area)
    if difficulty:
        clauses.append("difficulty = ?")
        params.append(difficulty)

    where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, int(limit)))

    with _connect(db_path) as connection:
        rows = connection.execute(
            f"""
            SELECT question, question_md5
            FROM questions
            {where_sql}
            ORDER BY created_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

    return [
        {
            "question": str(row["question"]),
            "question_md5": str(row["question_md5"] or question_md5(str(row["question"]))),
        }
        for row in rows
        if str(row["question"]).strip()
    ]


def get_recent_question_texts(
    db_path: str,
    learning_area: str | None = None,
    difficulty: str | None = None,
    limit: int = 500,
) -> list[str]:
    ensure_initialized(db_path)
    clauses: list[str] = []
    params: list[object] = []

    if learning_area:
        clauses.append("learning_area = ?")
        params.append(learning_area)
    if difficulty:
        clauses.append("difficulty = ?")
        params.append(difficulty)

    where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, int(limit)))

    with _connect(db_path) as connection:
        rows = connection.execute(
            f"""
            SELECT question
            FROM questions
            {where_sql}
            ORDER BY created_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

    return [str(row["question"]) for row in rows if str(row["question"]).strip()]


def get_questions_by_ids(db_path: str, question_ids: list[str]) -> dict[str, dict[str, object]]:
    ensure_initialized(db_path)
    if not question_ids:
        return {}

    placeholders = ",".join("?" for _ in question_ids)
    with _connect(db_path) as connection:
        rows = connection.execute(
            f"""
            SELECT question_id, learning_area, difficulty, correct_option_key, solution_steps_json
            FROM questions
            WHERE question_id IN ({placeholders})
            """,
            question_ids,
        ).fetchall()

    return {
        str(row["question_id"]): {
            "learning_area": str(row["learning_area"]),
            "difficulty": str(row["difficulty"]),
            "correct_option_key": str(row["correct_option_key"]),
            "solution_steps": json.loads(str(row["solution_steps_json"])),
        }
        for row in rows
    }


def insert_answer_attempts(db_path: str, records: list[dict[str, object]]) -> None:
    ensure_initialized(db_path)
    with _connect(db_path) as connection:
        connection.executemany(
            """
            INSERT INTO answer_attempts (
                question_id,
                learning_area,
                difficulty,
                selected_option_key,
                is_correct
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    str(record["question_id"]),
                    str(record["learning_area"]),
                    str(record["difficulty"]),
                    str(record["selected_option_key"]),
                    int(bool(record["is_correct"])),
                )
                for record in records
            ],
        )
        connection.commit()


def get_success_rate_by_difficulty(db_path: str) -> dict[Literal["easy", "medium", "hard"], dict[str, float | int]]:
    ensure_initialized(db_path)
    with _connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT difficulty, COUNT(*) AS attempts, SUM(is_correct) AS correct
            FROM answer_attempts
            GROUP BY difficulty
            """
        ).fetchall()

    values: dict[Literal["easy", "medium", "hard"], dict[str, float | int]] = {
        difficulty: {"attempts": 0, "correct": 0, "success_rate": 0.0}
        for difficulty in DIFFICULTIES
    }

    for row in rows:
        difficulty = str(row["difficulty"])
        if difficulty not in values:
            continue
        attempts = int(row["attempts"] or 0)
        correct = int(row["correct"] or 0)
        values[difficulty] = {
            "attempts": attempts,
            "correct": correct,
            "success_rate": round((correct / attempts) * 100, 2) if attempts else 0.0,
        }

    return values


def get_metrics_summary(db_path: str) -> dict[str, float | int]:
    ensure_initialized(db_path)
    with _connect(db_path) as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS attempts, SUM(is_correct) AS correct FROM answer_attempts"
        ).fetchone()

    attempts = int(row["attempts"] or 0)
    correct = int(row["correct"] or 0)
    return {
        "total_questions_answered": attempts,
        "success_rate": round((correct / attempts) * 100, 2) if attempts else 0.0,
    }


def get_details_by_learning_area(db_path: str) -> dict[str, dict[Literal["easy", "medium", "hard"], dict[str, float | int]]]:
    ensure_initialized(db_path)
    with _connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT learning_area, difficulty, COUNT(*) AS attempts, SUM(is_correct) AS correct
            FROM answer_attempts
            GROUP BY learning_area, difficulty
            """
        ).fetchall()

    details: dict[str, dict[Literal["easy", "medium", "hard"], dict[str, float | int]]] = {}
    for row in rows:
        learning_area = str(row["learning_area"])
        difficulty = str(row["difficulty"])
        if difficulty not in DIFFICULTIES:
            continue

        area_store = details.setdefault(
            learning_area,
            {
                "easy": {"attempts": 0, "correct": 0, "success_rate": 0.0},
                "medium": {"attempts": 0, "correct": 0, "success_rate": 0.0},
                "hard": {"attempts": 0, "correct": 0, "success_rate": 0.0},
            },
        )

        attempts = int(row["attempts"] or 0)
        correct = int(row["correct"] or 0)
        area_store[difficulty] = {
            "attempts": attempts,
            "correct": correct,
            "success_rate": round((correct / attempts) * 100, 2) if attempts else 0.0,
        }

    return details

