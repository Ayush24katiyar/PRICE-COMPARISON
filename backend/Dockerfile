# syntax=docker/dockerfile:1
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    UV_NO_SYNC=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

RUN uv run playwright install --with-deps chromium \
    && chmod -R 755 /ms-playwright

COPY . .

RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/.browser \
    && chown -R appuser:appuser /app

USER appuser

ENV BROWSER_CHANNEL=chromium \
    HEADLESS=true

EXPOSE 8000

# Render sets PORT (usually 10000) and routes only to it; default to 8000 locally.
CMD ["sh", "-c", "uv run uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
