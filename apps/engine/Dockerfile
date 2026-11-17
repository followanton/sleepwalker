# syntax=docker/dockerfile:1
#
# One image for the Sleepwalker engine API, the queue worker and the MCP
# server. Only the command differs:
#
#   engine (default): uvicorn engine_service:app --host 0.0.0.0 --port 8000
#   worker:           python visibility_probe_worker.py
#   mcp:              uvicorn mcp_server_cloud:app --host 0.0.0.0 --port 8002
#
# Configuration comes from environment variables; see .env.example.

FROM ghcr.io/astral-sh/uv:0.11.32 AS uv

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:${PATH}"

COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /app

# Install the locked dependencies first so code changes reuse this layer.
COPY pyproject.toml uv.lock ./
COPY vendor/ ./vendor/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# Application code (see .dockerignore for what stays out).
COPY . .

# Run as an unprivileged user. The code and the virtual environment stay owned
# by root, so the process cannot modify them; it only writes to the temp dir.
RUN groupadd --system --gid 10001 sleepwalker \
    && useradd --system --uid 10001 --gid sleepwalker --no-create-home \
       --home-dir /nonexistent --shell /usr/sbin/nologin sleepwalker
USER sleepwalker

EXPOSE 8000

CMD ["uvicorn", "engine_service:app", "--host", "0.0.0.0", "--port", "8000"]
