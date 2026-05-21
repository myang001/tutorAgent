FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN groupadd --system appgroup && useradd --system --gid appgroup --create-home appuser

COPY requirements.txt /app/requirements.txt
RUN python -m pip install --no-cache-dir --upgrade pip && \
    python -m pip install --no-cache-dir -r /app/requirements.txt

COPY . /app

RUN mkdir -p /var/data && chown -R appuser:appgroup /app /var/data

USER appuser

ENV PORT=8000
ENV SQLITE_PATH=/var/data/tutor_agent.sqlite3

ENV CORS_ALLOW_ORIGINS=*
ENV CORS_ALLOW_METHODS=GET,POST,OPTIONS
ENV CORS_ALLOW_HEADERS=*
ENV CORS_ALLOW_CREDENTIALS=false

ENV OPENAI_MODEL=gpt-5.4
ENV OPENAI_JUDGE_MODEL=gpt-5.4
ENV DEBUG_ERRORS=true
ENV SKIP_SSL_VERIFY=true
ENV OPENAI_TIMEOUT_SECONDS=30
ENV DEFAULT_LEARNING_AREA=general
ENV DEFAULT_QUESTION_COUNT=5
ENV MAX_QUESTION_COUNT=10
ENV DEFAULT_SHOW_SOLUTION=true

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]

