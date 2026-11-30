# syntax=docker/dockerfile:1.7
# rag-embedding: local, CPU-only BGE-M3 dense embedding service.
# Build context: repository root.
FROM python:3.12.16-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app \
 && mkdir -p /models && chown app:app /models

WORKDIR /app

# CPU-only torch wheel (amd64 and arm64 wheels are published on this index; no CUDA libraries).
ARG TORCH_VERSION=2.15.0
RUN pip install --index-url https://download.pytorch.org/whl/cpu "torch==${TORCH_VERSION}+cpu" \
      --extra-index-url https://pypi.org/simple

COPY apps/embedding/requirements.txt /tmp/requirements.txt
COPY apps/embedding/constraints.txt /tmp/constraints.txt
RUN pip install -r /tmp/requirements.txt -c /tmp/constraints.txt

COPY apps/embedding/app /app/app
COPY apps/embedding/tests /app/tests
COPY scripts/models /app/scripts/models

# Runtime is offline: no hub downloads, no telemetry. Model preparation overrides these explicitly.
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_DATASETS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    DO_NOT_TRACK=1 \
    TOKENIZERS_PARALLELISM=false \
    MODEL_ROOT=/models \
    HOME=/tmp

USER app
EXPOSE 8001
HEALTHCHECK --interval=15s --timeout=5s --start-period=180s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8001/ready', timeout=4).status==200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "1", "--no-server-header"]
