"""Liveness and readiness endpoints."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class StatusResponse(BaseModel):
    status: Literal["UP", "READY"]


@router.get("/health", response_model=StatusResponse)
async def health() -> StatusResponse:
    """Report that the process is alive."""

    return StatusResponse(status="UP")


@router.get("/ready", response_model=StatusResponse)
async def ready() -> StatusResponse:
    """Report that the service is ready to receive traffic."""

    return StatusResponse(status="READY")
