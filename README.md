# NSW Year 8 Maths Question Agent (MVP1)

> [!WARNING]
> `SKIP_SSL_VERIFY=true` is enabled by default for **all environments** in this MVP.
> This disables TLS certificate verification for OpenAI HTTP requests and is unsafe for production.
> Switch `SKIP_SSL_VERIFY=false` before any production deployment.

FastAPI + LangChain service that generates Year 8 NSW Australia maths questions using OpenAI (`gpt-4.1`).

## Features

- GET API endpoint: `/questions`
- Browser UI at `/` for selecting learning area, question count, and difficulty
- Browser UI includes difficulty toggle buttons to filter returned questions by response difficulty
- Browser UI includes `Download PDF` to export the currently visible questions (questions only, no solution steps)
- Browser UI includes a per-question solution-step toggle (collapsed by default)
- Returns `list[object]` where each item has:
  - `question` (string)
  - `difficulty` (`easy` | `medium` | `hard`)
  - `solution_steps` (`list[string]`, included by default)
- Optional query parameter:
  - `difficulty` -> `easy`, `medium`, or `hard`
  - `show_solution` -> `true` or `false` (defaults from `DEFAULT_SHOW_SOLUTION`)
- Defaults:
  - `learning_area` -> `general` when missing or whitespace-only
  - `count` -> `5` when missing
  - `count` is clamped to max `10`
- On provider/parsing failures, returns `502`
- With `DEBUG_ERRORS=true` (default), `502` includes provider message + raw traceback

## Project Structure

- `app/main.py`: FastAPI routes and error mapping
- `app/agent.py`: LangChain + OpenAI question generation
- `app/static/index.html`: browser UI
- `app/static/styles.css`: UI styles
- `app/static/app.js`: browser-side API integration
- `app/config.py`: environment-backed settings
- `tests/test_questions_api.py`: API behavior tests
- `tests/test_ui.py`: UI route and static asset tests
- `scripts/run_local.py`: tiny local runner

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set your key in `.env`:

```text
OPENAI_API_KEY=your_real_key_here
```

## Run

```powershell
python scripts/run_local.py
```

Or with uvicorn directly:

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## API Usage

Open the UI in your browser:

```text
http://127.0.0.1:8000/
```

Use the form to:

- select a maths learning area
- choose between 1 and 10 questions
- optionally set difficulty to `easy`, `medium`, or `hard`
- use the `All / Easy / Medium / Hard` toggle buttons to filter the questions already returned on screen
- click `Download PDF` to export the currently visible (filtered) question statements with metadata

Solution-step behavior is controlled by API defaults:

Environment-driven default:

- set `DEFAULT_SHOW_SOLUTION=true` or `DEFAULT_SHOW_SOLUTION=false` in `.env`
- when `show_solution` is omitted from requests, the API uses `DEFAULT_SHOW_SOLUTION`
- the UI provides `Show solution steps` toggles only when `solution_steps` are present

Health check:

```powershell
Invoke-RestMethod -Method Get "http://127.0.0.1:8000/health"
```

Questions with defaults (`learning_area=general`, `count=5`, mixed difficulty):

```powershell
Invoke-RestMethod -Method Get "http://127.0.0.1:8000/questions"
```

Questions with explicit input (count is clamped to 10):

```powershell
Invoke-RestMethod -Method Get "http://127.0.0.1:8000/questions?learning_area=algebra&count=15"
```

Questions with explicit difficulty:

```powershell
Invoke-RestMethod -Method Get "http://127.0.0.1:8000/questions?learning_area=ratio&difficulty=hard&count=5"
```

Questions without solution steps:

```powershell
Invoke-RestMethod -Method Get "http://127.0.0.1:8000/questions?learning_area=algebra&count=5&show_solution=false"
```

Example response shape:

```json
[
  {
    "question": "A school canteen sells meal deals...",
    "difficulty": "medium",
    "solution_steps": [
      "Define variables for each meal deal component.",
      "Set up an equation using the given prices.",
      "Solve the equation and check the result in context."
    ]
  }
]
```

## Test

```powershell
pytest -q
```
