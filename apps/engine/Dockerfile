# One image for the Sleepwalker engine API, the queue worker and the MCP
# server. Only the command differs:
#
#   engine (default): sh serve.sh engine   (port 8000, updates the database first)
#   worker:           python visibility_probe_worker.py
#   mcp:              sh serve.sh mcp      (port 8002)
#
# Configuration comes from environment variables; see .env.example.
#
# The base images are pinned by digest, so a changed tag cannot change the build.
# "docker buildx imagetools inspect IMAGE:TAG" shows the current digest of a tag.

FROM ghcr.io/astral-sh/uv:0.11.32@sha256:df4cae8f3a96d175e2e5f992e597550000edbe78fdc2594d5cd8de1a217f504c AS uv

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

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

CMD ["sh", "serve.sh", "engine"]
