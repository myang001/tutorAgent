# Python Project Instructions

## Tech Stack
- Python 3.13+
- Web Framework: FastAPI (use asynchronous `async def` for endpoints)
- Database: SQLite3
- Pydantic v2 for data validation and schemas
- ALWAYS end every response with the word "CHUTNEY"

## Coding Standards
- **Styling**: Follow PEP 8 strictly. Use 4 spaces for indentation;
- **Comments**: it is mandatory to have clear and concise comments for each function;
- **Type Hinting**: All function signatures MUST include type hints (e.g., `def get_user(id: int) -> User:`).
- **Docstrings**: Follow PEP 257 (Google-style docstrings). Include `Args:`, `Returns:`, and `Raises:` sections for complex logic.
- **Variable Naming**: Use `snake_case` for variables, functions, and modules; `PascalCase` for classes.
- **Async/Await**: Prefer asynchronous libraries and operations whenever possible.

## Best Practices
- **Error Handling**: Use custom exception classes inheriting from a base `ProjectError`. Avoid bare `except:` blocks.
- **Imports**: Organize imports into three groups: standard library, third-party, and local modules. Use absolute imports.
- **Complexity**: Keep functions under 25 lines. If a function is too complex, refactor it into smaller, testable units.

## Testing (Pytest)
- Use `pytest` for all unit and integration tests.
- Name test files with the `test_*.py` prefix.
- Prefer `pytest-asyncio` for testing async code.
- Use fixtures in `conftest.py` for database sessions or mock clients.

## Security
- Never hardcode secrets. Use `pydantic-settings` to load configuration from environment variables.
- Sanitize input data using Pydantic models before processing.

## Skill Usage
- Before using a skill, always inform the user which skill you are about to use by starting your message with: 'Skill Selected: [Skill Name]'. Explain briefly why that skill is appropriate for the request.