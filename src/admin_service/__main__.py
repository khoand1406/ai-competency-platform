"""Run the admin service with ``python -m admin_service``."""

import uvicorn

from admin_service.config import get_settings


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "admin_service.main:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
    )


if __name__ == "__main__":
    main()
