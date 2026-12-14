"""Tests for service health endpoints."""

from fastapi.testclient import TestClient

from admin_service.config import Settings
from admin_service.main import create_app


def test_health_reports_up() -> None:
    with TestClient(create_app(Settings(environment="test"))) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "UP"}


def test_ready_reports_ready() -> None:
    with TestClient(create_app(Settings(environment="test"))) as client:
        response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "READY"}
