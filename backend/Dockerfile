# CanaryLab API image (Build Guide Rev 2, Phase 10).
# Serves stored runs from a mounted SQLite file. No Ollama and no secrets in the image.
# Pattern follows the uv Docker guide (docs.astral.sh/uv/guides/integration/docker/).
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    UV_PYTHON_DOWNLOADS=0 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first (cached layer), then the project itself.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project

COPY pyproject.toml uv.lock ./
COPY app ./app

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked

ENV PATH="/app/.venv/bin:$PATH" \
    CANARYLAB_DB_PATH=/data/canarylab.db

# Transcripts are looked up under ./transcripts (relative to /app); mount them there.
RUN mkdir -p /data /app/transcripts

EXPOSE 8000

# Render (and similar hosts) pass the port in $PORT; default 8000 for docker-compose.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
