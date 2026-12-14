.PHONY: install build run test lint typecheck migrate-up migrate-down docker-build docker-push swagger-gen

install:
	uv sync --locked --extra dev

build:
	uv build

run:
	uv run python -m admin_service

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy src

migrate-up:
	@echo "Database migrations are not configured yet"

migrate-down:
	@echo "Database migrations are not configured yet"

docker-build:
	docker build -t admin-service:dev .

docker-push:
	docker push admin-service:dev

swagger-gen:
	uv run python -c "import json; from admin_service.main import app; print(json.dumps(app.openapi(), indent=2))"
