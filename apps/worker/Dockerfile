# syntax=docker/dockerfile:1.7
# rag-worker / rag-scheduler: Celery worker with local parsers and OCR (Tesseract eng + khm).
# Build context: repository root.
FROM python:3.12.16-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app:/app/packages HOME=/tmp \
    LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false HF_HUB_OFFLINE=1 DO_NOT_TRACK=1 OMP_THREAD_LIMIT=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-khm \
 && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app
WORKDIR /app
COPY packages/requirements-core.txt /tmp/req/core.txt
COPY apps/worker/requirements.txt /tmp/req/worker.txt
COPY packages/constraints.txt /tmp/req/constraints.txt
RUN pip install -r /tmp/req/core.txt -r /tmp/req/worker.txt -c /tmp/req/constraints.txt

FROM base AS runtime
COPY packages /app/packages
COPY apps/worker/app /app/app
COPY tests/fixtures/connectors /app/fixtures/connectors
USER app
HEALTHCHECK --interval=30s --timeout=15s --start-period=60s --retries=3 \
  CMD celery -A app.celery_app inspect ping -d "celery@$HOSTNAME" --timeout 10 >/dev/null || exit 1
CMD ["celery", "-A", "app.celery_app", "worker", "--loglevel=INFO", "--concurrency=2", "-Q", "ingest,embed,maintenance", "--without-gossip", "--without-mingle"]

FROM runtime AS dev
USER root
COPY packages/requirements-dev.txt /tmp/req/dev.txt
RUN pip install -r /tmp/req/dev.txt -c /tmp/req/constraints.txt
COPY tests /app/repo-tests
COPY scripts /app/scripts
COPY pyproject.toml /app/pyproject.toml
USER app
