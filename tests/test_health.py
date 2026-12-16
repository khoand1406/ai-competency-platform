"""Tests for service health endpoints."""

from pathlib import Path

import pytest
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


def test_admin_settings_read_shared_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "ADMIN_PORT=8081\nADMIN_DOCS_PATH=/reference\nSEACF_WORKSPACE=.cache\n", encoding="utf-8"
    )
    monkeypatch.setenv("ADMIN_PORT", "8082")
    settings = Settings(environment="development")
    assert settings.port == 8082
    assert create_app(settings).docs_url == "/reference"
    assert create_app(Settings(environment="production")).docs_url is None
