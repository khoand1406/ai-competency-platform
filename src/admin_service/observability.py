"""Request-level Prometheus instrumentation."""

from time import perf_counter

from fastapi import FastAPI, Request, Response
from prometheus_client import Counter, Histogram
from starlette.middleware.base import RequestResponseEndpoint

HTTP_REQUESTS = Counter(
    "admin_http_requests_total",
    "Total HTTP requests handled by the admin service.",
    ("method", "path", "status"),
)
HTTP_REQUEST_DURATION = Histogram(
    "admin_http_request_duration_seconds",
    "HTTP request duration in seconds.",
    ("method", "path"),
)


def instrument(app: FastAPI) -> None:
    """Attach lightweight Prometheus request instrumentation."""

    @app.middleware("http")
    async def record_request(request: Request, call_next: RequestResponseEndpoint) -> Response:
        started_at = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            path = request.url.path
            HTTP_REQUESTS.labels(request.method, path, str(status)).inc()
            HTTP_REQUEST_DURATION.labels(request.method, path).observe(perf_counter() - started_at)
