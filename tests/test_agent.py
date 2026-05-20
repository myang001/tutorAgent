import asyncio
import json

import pytest

from app.agent import _parse_questions, generate_questions
from app.config import Settings


class FakeCalculatorMCPTool:
    name = "calculator"

    def __init__(
        self,
        *,
        calls: dict[str, int] | None = None,
        expected_expression: str | None = None,
        result: int | float = 24.25,
    ) -> None:
        self.calls = calls
        self.expected_expression = expected_expression
        self.result = result

    def invoke(self, _args: dict[str, object]) -> str:
        raise NotImplementedError("StructuredTool does not support sync invocation.")

    async def ainvoke(self, args: dict[str, object]) -> str:
        await asyncio.sleep(0)
        expression = str(args["expression"])
        if self.expected_expression is not None:
            assert expression == self.expected_expression
        if self.calls is not None:
            self.calls["calculator"] += 1
        return json.dumps({"expression": expression, "result": self.result}, ensure_ascii=True)


@pytest.fixture(autouse=True)
def stub_calculator_mcp_tools(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.agent.get_calculator_mcp_tools",
        lambda *, command, timeout_seconds: [FakeCalculatorMCPTool()],
    )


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
    assert parsed[0]["correct_answer_text"] == "4"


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


def test_parse_questions_corrects_mismatched_key_and_answer_text() -> None:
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

    parsed = _parse_questions(raw_text, requested_difficulty=None)

    assert len(parsed) == 1
    assert parsed[0]["correct_option_key"] == "C"
    assert parsed[0]["correct_answer_text"] == "14"


def test_parse_questions_derives_key_when_correct_option_key_missing() -> None:
    raw_text = """
    [
      {
        "question": "Q1",
        "difficulty": "medium",
        "options": ["8", "10", "12", "14"],
        "correct_answer_text": "12",
        "solution_steps": ["Step 1"]
      }
    ]
    """.strip()

    parsed = _parse_questions(raw_text, requested_difficulty=None)

    assert len(parsed) == 1
    assert parsed[0]["correct_option_key"] == "C"


def test_generate_questions_uses_judge_model_and_retries(monkeypatch) -> None:
    calls: dict[str, int] = {"generator": 0, "judge": 0}
    used_models: list[str] = []

    class FakeResponse:
        def __init__(self, content: str):
            self.content = content

    class FakeChatOpenAI:
        def __init__(self, *, model: str, **_: object) -> None:
            self.model = model
            used_models.append(model)

        def bind_tools(self, _tools: list[object]) -> "FakeChatOpenAI":
            return self

        def invoke(self, messages: list[object]) -> FakeResponse:
            if self.model == "gen-model":
                calls["generator"] += 1
                if calls["generator"] == 1:
                    return FakeResponse(
                        """
                        [
                          {
                            "question": "Q1-initial",
                            "difficulty": "medium",
                            "options": ["1", "2", "3", "4"],
                            "correct_option_key": "B",
                            "correct_answer_text": "2",
                            "solution_steps": ["Step 1"]
                          },
                          {
                            "question": "Q2",
                            "difficulty": "medium",
                            "options": ["5", "6", "7", "8"],
                            "correct_option_key": "C",
                            "correct_answer_text": "7",
                            "solution_steps": ["Step 1"]
                          }
                        ]
                        """.strip()
                    )

                return FakeResponse(
                    """
                    [
                      {
                        "question": "Q1-retry",
                        "difficulty": "medium",
                        "options": ["10", "11", "12", "13"],
                        "correct_option_key": "C",
                        "correct_answer_text": "12",
                        "solution_steps": ["Step 1"]
                      }
                    ]
                    """.strip()
                )

            calls["judge"] += 1
            judge_input = str(getattr(messages[-1], "content", ""))
            if "Q1-initial" in judge_input:
                return FakeResponse('{"is_valid": false, "reason": "wrong math"}')

            return FakeResponse('{"is_valid": true, "reason": "ok"}')

    monkeypatch.setattr("app.agent.ChatOpenAI", FakeChatOpenAI)
    monkeypatch.setattr("app.agent.get_recent_question_signatures", lambda **_: [])

    settings = Settings(
        OPENAI_API_KEY="test-key",
        OPENAI_MODEL="gen-model",
        OPENAI_JUDGE_MODEL="judge-model",
    )
    questions = generate_questions(
        learning_area="general",
        count=2,
        difficulty="medium",
        settings=settings,
    )

    assert len(questions) == 2
    assert questions[0]["question"] == "Q1-retry"
    assert questions[1]["question"] == "Q2"
    assert "gen-model" in used_models
    assert "judge-model" in used_models
    assert calls["generator"] == 2


def test_generate_questions_fails_after_retry_limit(monkeypatch) -> None:
    calls: dict[str, int] = {"generator": 0}

    class FakeResponse:
        def __init__(self, content: str):
            self.content = content

    class FakeChatOpenAI:
        def __init__(self, *, model: str, **_: object) -> None:
            self.model = model

        def bind_tools(self, _tools: list[object]) -> "FakeChatOpenAI":
            return self

        def invoke(self, _messages: list[object]) -> FakeResponse:
            if self.model == "gen-model":
                calls["generator"] += 1
                return FakeResponse(
                    """
                    [
                      {
                        "question": "Always bad",
                        "difficulty": "medium",
                        "options": ["1", "2", "3", "4"],
                        "correct_option_key": "A",
                        "correct_answer_text": "1",
                        "solution_steps": ["Step 1"]
                      }
                    ]
                    """.strip()
                )

            return FakeResponse('{"is_valid": false, "reason": "still wrong"}')

    monkeypatch.setattr("app.agent.ChatOpenAI", FakeChatOpenAI)
    monkeypatch.setattr("app.agent.get_recent_question_signatures", lambda **_: [])

    settings = Settings(
        OPENAI_API_KEY="test-key",
        OPENAI_MODEL="gen-model",
        OPENAI_JUDGE_MODEL="judge-model",
    )

    with pytest.raises(ValueError, match="after retries"):
        generate_questions(
            learning_area="general",
            count=1,
            difficulty="medium",
            settings=settings,
        )

    # Initial generation + two retries.
    assert calls["generator"] == 3


def test_generate_questions_retries_when_candidate_is_too_similar(monkeypatch) -> None:
    calls: dict[str, int] = {"generator": 0}

    class FakeResponse:
        def __init__(self, content: str):
            self.content = content

    class FakeChatOpenAI:
        def __init__(self, *, model: str, **_: object) -> None:
            self.model = model

        def bind_tools(self, _tools: list[object]) -> "FakeChatOpenAI":
            return self

        def invoke(self, _messages: list[object]) -> FakeResponse:
            if self.model == "gen-model":
                calls["generator"] += 1
                if calls["generator"] == 1:
                    return FakeResponse(
                        """
                        [
                          {
                            "question": "Find the total cost for 3 notebooks at $4 each plus a $2 pen.",
                            "difficulty": "medium",
                            "options": ["$12", "$14", "$15", "$16"],
                            "correct_option_key": "B",
                            "correct_answer_text": "$14",
                            "solution_steps": ["3 x 4 = 12", "12 + 2 = 14"]
                          }
                        ]
                        """.strip()
                    )
                return FakeResponse(
                    """
                    [
                      {
                        "question": "A cinema sells 5 tickets at $7 each and one drink for $4. What is the total?",
                        "difficulty": "medium",
                        "options": ["$35", "$37", "$39", "$40"],
                        "correct_option_key": "B",
                        "correct_answer_text": "$39",
                        "solution_steps": ["5 x 7 = 35", "35 + 4 = 39"]
                      }
                    ]
                    """.strip()
                )

            return FakeResponse('{"is_valid": true, "reason": "ok"}')

    monkeypatch.setattr("app.agent.ChatOpenAI", FakeChatOpenAI)
    monkeypatch.setattr(
        "app.agent.get_recent_question_signatures",
        lambda **_: [
            {
                "question": "Find the total cost for 4 notebooks at $4 each plus a $2 pen.",
                "question_md5": "ignore",
            }
        ],
    )

    settings = Settings(
        OPENAI_API_KEY="test-key",
        OPENAI_MODEL="gen-model",
        OPENAI_JUDGE_MODEL="judge-model",
    )
    questions = generate_questions(
        learning_area="number and algebra",
        count=1,
        difficulty="medium",
        settings=settings,
    )

    assert len(questions) == 1
    assert "cinema" in questions[0]["question"].lower()
    assert calls["generator"] == 2


def test_generate_questions_supports_question_duplicate_check_tool_call(monkeypatch) -> None:
    calls: dict[str, int] = {"generator": 0}

    class FakeResponse:
        def __init__(self, content: str, tool_calls: list[dict[str, object]] | None = None):
            self.content = content
            self.tool_calls = tool_calls or []

    class FakeChatOpenAI:
        def __init__(self, *, model: str, **_: object) -> None:
            self.model = model

        def bind_tools(self, _tools: list[object]) -> "FakeChatOpenAI":
            return self

        def invoke(self, _messages: list[object]) -> FakeResponse:
            if self.model == "gen-model":
                calls["generator"] += 1
                if calls["generator"] == 1:
                    return FakeResponse(
                        "",
                        tool_calls=[
                            {
                                "id": "call-1",
                                "name": "question_duplicate_check",
                                "args": {
                                    "question_text": "A bus has 18 students and 7 more board at the next stop. How many now?"
                                },
                            }
                        ],
                    )

                return FakeResponse(
                    """
                    [
                      {
                        "question": "A bus has 18 students and 7 more board at the next stop. How many now?",
                        "difficulty": "easy",
                        "options": ["23", "24", "25", "26"],
                        "correct_answer_text": "25",
                        "solution_steps": ["18 + 7 = 25"]
                      }
                    ]
                    """.strip()
                )

            return FakeResponse('{"is_valid": true, "reason": "ok"}')

    monkeypatch.setattr("app.agent.ChatOpenAI", FakeChatOpenAI)
    monkeypatch.setattr("app.agent.get_recent_question_signatures", lambda **_: [])

    settings = Settings(
        OPENAI_API_KEY="test-key",
        OPENAI_MODEL="gen-model",
        OPENAI_JUDGE_MODEL="judge-model",
    )
    questions = generate_questions(
        learning_area="general",
        count=1,
        difficulty="easy",
        settings=settings,
    )

    assert len(questions) == 1
    assert questions[0]["correct_option_key"] == "C"
    assert calls["generator"] == 2


def test_generate_questions_supports_calculator_tool_call(monkeypatch) -> None:
    calls: dict[str, int] = {"generator": 0, "calculator": 0}

    class FakeResponse:
        def __init__(self, content: str, tool_calls: list[dict[str, object]] | None = None):
            self.content = content
            self.tool_calls = tool_calls or []

    class FakeChatOpenAI:
        def __init__(self, *, model: str, **_: object) -> None:
            self.model = model

        def bind_tools(self, _tools: list[object]) -> "FakeChatOpenAI":
            return self

        def invoke(self, _messages: list[object]) -> FakeResponse:
            if self.model == "gen-model":
                calls["generator"] += 1
                if calls["generator"] == 1:
                    return FakeResponse(
                        "",
                        tool_calls=[
                            {
                                "id": "calc-1",
                                "name": "calculator",
                                "args": "(18.5 * 3 - 7) / 2",
                            }
                        ],
                    )

                return FakeResponse(
                    """
                    [
                      {
                        "question": "A bus has 18 students and 7 more board at the next stop. How many now?",
                        "difficulty": "easy",
                        "options": ["23", "24", "25", "26"],
                        "correct_answer_text": "25",
                        "solution_steps": ["18 + 7 = 25"]
                      }
                    ]
                    """.strip()
                )

            return FakeResponse('{"is_valid": true, "reason": "ok"}')

    monkeypatch.setattr("app.agent.ChatOpenAI", FakeChatOpenAI)
    monkeypatch.setattr("app.agent.get_recent_question_signatures", lambda **_: [])
    monkeypatch.setattr(
        "app.agent.get_calculator_mcp_tools",
        lambda *, command, timeout_seconds: [
            FakeCalculatorMCPTool(
                calls=calls,
                expected_expression="(18.5 * 3 - 7) / 2",
            )
        ],
    )

    settings = Settings(
        OPENAI_API_KEY="test-key",
        OPENAI_MODEL="gen-model",
        OPENAI_JUDGE_MODEL="judge-model",
    )
    questions = generate_questions(
        learning_area="general",
        count=1,
        difficulty="easy",
        settings=settings,
    )

    assert len(questions) == 1
    assert calls["calculator"] == 1


def test_generate_questions_supports_multi_round_tool_calls(monkeypatch) -> None:
    calls: dict[str, int] = {"generator": 0, "calculator": 0}

    class FakeResponse:
        def __init__(self, content: str, tool_calls: list[dict[str, object]] | None = None):
            self.content = content
            self.tool_calls = tool_calls or []

    class FakeChatOpenAI:
        def __init__(self, *, model: str, **_: object) -> None:
            self.model = model

        def bind_tools(self, _tools: list[object]) -> "FakeChatOpenAI":
            return self

        def invoke(self, _messages: list[object]) -> FakeResponse:
            if self.model != "gen-model":
                return FakeResponse('{"is_valid": true, "reason": "ok"}')

            calls["generator"] += 1
            if calls["generator"] == 1:
                return FakeResponse(
                    "",
                    tool_calls=[
                        {
                            "id": "calc-1",
                            "name": "calculator",
                            "args": "(18.5 * 3 - 7) / 2",
                        }
                    ],
                )

            if calls["generator"] == 2:
                return FakeResponse(
                    "",
                    tool_calls=[
                        {
                            "id": "dup-1",
                            "name": "question_duplicate_check",
                            "args": {"question_text": "A bus has 18 students and 7 more board at the next stop. How many now?"},
                        }
                    ],
                )

            return FakeResponse(
                """
                [
                  {
                    "question": "A bus has 18 students and 7 more board at the next stop. How many now?",
                    "difficulty": "easy",
                    "options": ["23", "24", "25", "26"],
                    "correct_answer_text": "25",
                    "solution_steps": ["18 + 7 = 25"]
                  }
                ]
                """.strip()
            )

    monkeypatch.setattr("app.agent.ChatOpenAI", FakeChatOpenAI)
    monkeypatch.setattr("app.agent.get_recent_question_signatures", lambda **_: [])
    monkeypatch.setattr(
        "app.agent.get_calculator_mcp_tools",
        lambda *, command, timeout_seconds: [
            FakeCalculatorMCPTool(
                calls=calls,
                expected_expression="(18.5 * 3 - 7) / 2",
            )
        ],
    )

    settings = Settings(
        OPENAI_API_KEY="test-key",
        OPENAI_MODEL="gen-model",
        OPENAI_JUDGE_MODEL="judge-model",
    )
    questions = generate_questions(
        learning_area="general",
        count=1,
        difficulty="easy",
        settings=settings,
    )

    assert len(questions) == 1
    assert calls["calculator"] == 1


def test_generate_questions_caches_history_across_tool_calls(monkeypatch) -> None:
    calls: dict[str, int] = {"generator": 0, "history_lookup": 0}

    class FakeResponse:
        def __init__(self, content: str, tool_calls: list[dict[str, object]] | None = None):
            self.content = content
            self.tool_calls = tool_calls or []

    class FakeChatOpenAI:
        def __init__(self, *, model: str, **_: object) -> None:
            self.model = model

        def bind_tools(self, _tools: list[object]) -> "FakeChatOpenAI":
            return self

        def invoke(self, _messages: list[object]) -> FakeResponse:
            if self.model == "gen-model":
                calls["generator"] += 1
                if calls["generator"] == 1:
                    return FakeResponse(
                        "",
                        tool_calls=[
                            {
                                "id": "call-1",
                                "name": "question_duplicate_check",
                                "args": {"question_text": "Q draft"},
                            },
                            {
                                "id": "call-2",
                                "name": "question_similarity_check",
                                "args": {"question_text": "Q draft"},
                            },
                        ],
                    )

                return FakeResponse(
                    """
                    [
                      {
                        "question": "A bus has 18 students and 7 more board at the next stop. How many now?",
                        "difficulty": "easy",
                        "options": ["23", "24", "25", "26"],
                        "correct_answer_text": "25",
                        "solution_steps": ["18 + 7 = 25"]
                      }
                    ]
                    """.strip()
                )

            return FakeResponse('{"is_valid": true, "reason": "ok"}')

    def fake_get_recent_question_signatures(**_: object) -> list[dict[str, str]]:
        calls["history_lookup"] += 1
        return [{"question": "Existing question", "question_md5": "existing-md5"}]

    monkeypatch.setattr("app.agent.ChatOpenAI", FakeChatOpenAI)
    monkeypatch.setattr("app.agent.get_recent_question_signatures", fake_get_recent_question_signatures)

    settings = Settings(
        OPENAI_API_KEY="test-key",
        OPENAI_MODEL="gen-model",
        OPENAI_JUDGE_MODEL="judge-model",
    )
    questions = generate_questions(
        learning_area="general",
        count=1,
        difficulty="easy",
        settings=settings,
    )

    assert len(questions) == 1
    # One lookup for tool calls + one lookup in generate_questions baseline history load.
    assert calls["history_lookup"] == 2


def test_generate_questions_fails_when_mcp_calculator_tool_is_missing(monkeypatch) -> None:
    class FakeResponse:
        def __init__(self, content: str):
            self.content = content

    class FakeChatOpenAI:
        def __init__(self, *, model: str, **_: object) -> None:
            self.model = model

        def bind_tools(self, _tools: list[object]) -> "FakeChatOpenAI":
            return self

        def invoke(self, _messages: list[object]) -> FakeResponse:
            if self.model == "gen-model":
                return FakeResponse(
                    """
                    [
                      {
                        "question": "Q1",
                        "difficulty": "easy",
                        "options": ["1", "2", "3", "4"],
                        "correct_answer_text": "1",
                        "solution_steps": ["Step 1"]
                      }
                    ]
                    """.strip()
                )
            return FakeResponse('{"is_valid": true, "reason": "ok"}')

    monkeypatch.setattr("app.agent.ChatOpenAI", FakeChatOpenAI)
    monkeypatch.setattr("app.agent.get_recent_question_signatures", lambda **_: [])
    monkeypatch.setattr(
        "app.agent.get_calculator_mcp_tools",
        lambda *, command, timeout_seconds: [],
    )

    settings = Settings(
        OPENAI_API_KEY="test-key",
        OPENAI_MODEL="gen-model",
        OPENAI_JUDGE_MODEL="judge-model",
    )

    with pytest.raises(RuntimeError, match="did not expose a calculator tool"):
        generate_questions(
            learning_area="general",
            count=1,
            difficulty="easy",
            settings=settings,
        )


