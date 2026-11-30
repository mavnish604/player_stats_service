FROM python:3.14-slim

WORKDIR /app

# Install uv for fast, reproducible dependency installation
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

COPY pyproject.toml README.md ./
COPY src ./src

RUN uv sync --no-dev --no-editable

EXPOSE 8000

CMD ["sh", "-c", "uv run uvicorn player_stats.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
