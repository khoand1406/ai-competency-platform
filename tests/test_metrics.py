"""Tests for Prometheus metrics."""

from fastapi.testclient import TestClient

from admin_service.config import Settings
from admin_service.main import create_app


def test_metrics_are_exposed() -> None:
    with TestClient(create_app(Settings(environment="test"))) as client:
        client.get("/health")
        response = client.get("/metrics")

    assert response.status_code == 200
    assert "admin_http_requests_total" in response.text
    assert "text/plain" in response.headers["content-type"]
