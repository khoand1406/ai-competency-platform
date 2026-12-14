"""Top-level API router."""

from fastapi import APIRouter

from admin_service.api.routes import health, metrics

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(metrics.router)
