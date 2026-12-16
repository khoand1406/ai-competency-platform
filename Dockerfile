FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src/admin_service ./src/admin_service
COPY src/platform_core ./src/platform_core
RUN pip install --no-cache-dir . \
    && addgroup --system app \
    && adduser --system --ingroup app app

USER app

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
	CMD python -c "import urllib.request; from admin_service.config import get_settings; urllib.request.urlopen(f'http://127.0.0.1:{get_settings().port}/health', timeout=2)"

ENTRYPOINT ["python", "-m", "admin_service"]
