# syntax=docker/dockerfile:1.7
# rag-e2e: Playwright test runner. Built from the pinned Node base image; installs only the
# Chromium build that matches @playwright/test 1.65.1 (no 2 GB all-browsers image).
# Build context: repository root.
FROM node:22.23.5-bookworm-slim
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    CI=1 \
    npm_config_update_notifier=false \
    npm_config_fund=false \
    npm_config_audit=false
WORKDIR /e2e
COPY tests/e2e/package.json tests/e2e/package-lock.json ./
RUN npm ci
# System libraries for Chromium (separate layer so a failed browser download does not repeat it).
RUN npx playwright install-deps chromium && rm -rf /var/lib/apt/lists/*
# Browser download, retried because large downloads can be interrupted on unstable links.
RUN for i in 1 2 3 4 5; do npx playwright install chromium && break; echo "retry $i"; sleep 10; done \
 && test -d /ms-playwright && chmod -R a+rX /ms-playwright
CMD ["npx", "playwright", "test"]
