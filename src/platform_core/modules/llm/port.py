"""Provider contract with data and instructions kept separate."""

from dataclasses import dataclass
from typing import Protocol

from platform_core.modules.evaluation.evaluation_context import ProviderStage


@dataclass(frozen=True, slots=True)
class StageRequest:
    stage: ProviderStage
    request_id: str
    instructions: str
    input_json: bytes
    schema_json: bytes
    payload_hash: str
    max_output_tokens: int
    deadline_monotonic: float
    config_fingerprint: str


@dataclass(frozen=True, slots=True)
class StageResponse:
    output: bytes
    provider: str = "fake"
    model_reported: str = "seacf-fake-v1"
    model_revision: str | None = None
    request_id: str | None = None
    finish_reason: str = "stop"
    input_tokens: int | None = None
    output_tokens: int | None = None


class ProviderFailure(Exception):
    def __init__(self, code: str, *, retry_after: float | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


class LLMClient(Protocol):
    async def generate(self, request: StageRequest) -> StageResponse: ...

    async def aclose(self) -> None: ...
