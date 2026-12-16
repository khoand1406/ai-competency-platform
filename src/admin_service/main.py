"""FastAPI application factory."""

from fastapi import FastAPI

from admin_service import __version__
from admin_service.api.router import api_router
from admin_service.config import Settings, get_settings
from admin_service.observability import instrument


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build an application instance with explicit, testable dependencies."""

    resolved_settings = settings or get_settings()
    application = FastAPI(
        title="Admin Service API",
        version=__version__,
        docs_url=resolved_settings.docs_path
        if resolved_settings.environment != "production"
        else None,
        redoc_url=None,
    )
    application.state.settings = resolved_settings
    instrument(application)
    application.include_router(api_router)
    return application


app = create_app()
