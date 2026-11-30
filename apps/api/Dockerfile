# syntax=docker/dockerfile:1.7
# rag-api: FastAPI application (also used for migrations, bootstrap, seeds, backups and tests).
# Build context: repository root.
FROM python:3.12.16-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app:/app/packages HOME=/tmp \
    LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false HF_HUB_OFFLINE=1 DO_NOT_TRACK=1
RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app \
 && mkdir -p /certs /backups && chown app:app /certs /backups
WORKDIR /app
COPY packages/requirements-core.txt /tmp/req/core.txt
COPY packages/constraints.txt /tmp/req/constraints.txt
RUN pip install -r /tmp/req/core.txt -c /tmp/req/constraints.txt

FROM base AS runtime
COPY packages /app/packages
COPY infra/migrations /app/infra/migrations
COPY scripts /app/scripts
COPY apps/api/app /app/app
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4).status==200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"]

FROM runtime AS dev
USER root
COPY packages/requirements-dev.txt /tmp/req/dev.txt
RUN pip install -r /tmp/req/dev.txt -c /tmp/req/constraints.txt
COPY apps/api/tests /app/tests
COPY tests /app/repo-tests
COPY pyproject.toml /app/pyproject.toml
USER app
