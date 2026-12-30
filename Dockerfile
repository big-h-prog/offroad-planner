# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /app

# Create non-root runtime user
RUN groupadd --system appuser && useradd --system --gid appuser --create-home appuser

COPY pyproject.toml README.md ./
COPY offroad_planner ./offroad_planner

RUN pip install --upgrade pip && pip install ".[gcp]" && mkdir -p /app/data && chown -R appuser:appuser /app

USER appuser

EXPOSE 8080

# Launch Google ADK API Server with Cloud Trace / OpenTelemetry export enabled
CMD ["adk", "api_server", "--host", "0.0.0.0", "--port", "8080", "--otel_to_cloud", "."]
