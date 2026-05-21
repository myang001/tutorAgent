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
- Browser UI includes `Download PDF` to export the currently visible MCQ questions and options
- Browser UI includes `Submit answers` to validate answers server-side and show score + per-question feedback
- Returns `list[object]` where each item has:
  - `question_id` (string)
  - `question` (string)
  - `difficulty` (`easy` | `medium` | `hard`)
  - `options` (`list[string]`, always exactly 4 options)
  - `correct_answer_text` (`string`, temporarily exposed for debugging)
- Server-only fields are generated and stored in SQLite per `question_id`:
  - `correct_option_key` (`A` | `B` | `C` | `D`)
  - `solution_steps` (`list[string]`, always generated)
- POST API endpoint: `/answers` to submit selected options and receive marking results
- GET API endpoint: `/stats/success-rate` to view aggregate success rate by difficulty
- Optional query parameter:
  - `difficulty` -> `easy`, `medium`, or `hard`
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
- `app/storage.py`: SQLite schema and data access helpers
- `app/calculator_core.py`: shared safe arithmetic evaluator used by the MCP calculator server
- `app/mcp/calculator_server.py`: local stdio FastMCP server for `calculator`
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
OPENAI_MODEL=gpt-4.1
OPENAI_JUDGE_MODEL=gpt-4.1
SQLITE_PATH=data/tutor_agent.sqlite3
MCP_CALCULATOR_COMMAND="python -m app.mcp.calculator_server"
MCP_CALCULATOR_TIMEOUT_SECONDS=5
CORS_ALLOW_ORIGINS=http://127.0.0.1:5500,http://localhost:5173
CORS_ALLOW_METHODS=GET,POST,OPTIONS
CORS_ALLOW_HEADERS=*
CORS_ALLOW_CREDENTIALS=false
```

### Calculator tool via local MCP server

- The app invokes `calculator` through a local stdio MCP server command.
- The local server implementation uses FastMCP from the Python MCP SDK.
- If MCP is unavailable or times out, calculator tool calls return an error payload.

## Run

```powershell
python scripts/run_local.py
```

Or with uvicorn directly:

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Docker

Build and run the app in a container:

```powershell
docker build -t tutor-agent:local .
docker run --rm -p 8000:8000 `
  -e OPENAI_API_KEY="your_real_key_here" `
  -e OPENAI_MODEL="gpt-4.1" `
  -e OPENAI_JUDGE_MODEL="gpt-4.1" `
  -e SQLITE_PATH="/var/data/tutor_agent.sqlite3" `
  -e CORS_ALLOW_ORIGINS="http://localhost:5173" `
  -v "${PWD}\\data:/var/data" `
  tutor-agent:local
```

## Deploy To Render (Docker)

- Commit `Dockerfile`, `.dockerignore`, and `render.yaml`.
- Create a new **Blueprint** service in Render and point it to this repository.
- Set `OPENAI_API_KEY` in the Render dashboard (secret value).
- Keep SQLite on a persistent disk using mount path `/var/data`.
- Update `CORS_ALLOW_ORIGINS` to your frontend domain(s), comma-separated.

Example production values:

```text
SQLITE_PATH=/var/data/tutor_agent.sqlite3
DEBUG_ERRORS=false
SKIP_SSL_VERIFY=false
CORS_ALLOW_ORIGINS=https://your-frontend-domain.com
CORS_ALLOW_METHODS=GET,POST,OPTIONS
CORS_ALLOW_HEADERS=*
CORS_ALLOW_CREDENTIALS=false
```

Run with explicit calculator MCP command override:

```powershell
$env:MCP_CALCULATOR_COMMAND = 'python -m app.mcp.calculator_server'
python scripts/run_local.py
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
- click `Download PDF` to export the currently visible (filtered) question statements, including options
- answer each question and click `Submit answers` to view score, correctness, and server-tracked success rates

Health check:

```powershell
Invoke-RestMethod -Method Get "http://127.0.0.1:8000/health"
```

Example health response:

```json
{
  "status": "ok",
  "db": {
    "path": "data/tutor_agent.sqlite3",
    "initialized": true
  }
}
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

Submit answers for server-side validation:

```powershell
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/answers" -ContentType "application/json" -Body '{"answers":[{"question_id":"abc123","selected_option_key":"B"}]}'
```

Get success rates by difficulty:

```powershell
Invoke-RestMethod -Method Get "http://127.0.0.1:8000/stats/success-rate"
```


Example response shape:

```json
[
  {
    "question_id": "a2d0c59b9af74de1b4572f30d7940e77",
    "question": "A school canteen sells meal deals...",
    "difficulty": "medium",
    "options": [
      "$6.20",
      "$6.80",
      "$7.40",
      "$8.00"
    ]
  }
]
```

## Test

```powershell
pytest -q
```
