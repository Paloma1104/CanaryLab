# CanaryLab API image (Build Guide Rev 2, Phases 10-11).
# Build from the repo root:  docker build -f backend/Dockerfile .
# Serves stored runs only: no Ollama and no secrets in the image.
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
    --mount=type=bind,source=backend/uv.lock,target=uv.lock \
    --mount=type=bind,source=backend/pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project

COPY backend/pyproject.toml backend/uv.lock ./
COPY backend/app ./app

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked

# Template of the self-run scan notebook (scoring service, Step S6.3).
COPY kaggle/canarylab_model_scan.ipynb ./kaggle/canarylab_model_scan.ipynb

# Published seed (Phase 12 export): results DB, gzipped transcripts, hand-label sample.
# The read-only deploy (render.yaml) points CANARYLAB_DB_PATH and CANARYLAB_TRANSCRIPTS_DIR here.
COPY results/canarylab_seed.db /app/seed/canarylab_seed.db
COPY results/transcripts /app/seed/transcripts
COPY results/hand_label_sample.json /app/seed/hand_label_sample.json

# Defaults for docker-compose: a mounted DB and mounted transcripts.
ENV PATH="/app/.venv/bin:$PATH" \
    CANARYLAB_DB_PATH=/data/canarylab.db \
    CANARYLAB_TRANSCRIPTS_DIR=/app/transcripts \
    CANARYLAB_HAND_SAMPLE_PATH=/app/seed/hand_label_sample.json

RUN mkdir -p /data /app/transcripts

EXPOSE 8000

# Render (and similar hosts) pass the port in $PORT; default 8000 for docker-compose.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
