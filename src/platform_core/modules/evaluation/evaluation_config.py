"""Runtime limits for the M3 offline evaluator."""

from typing import Annotated, Literal

from pydantic import Field

from platform_core.modules.task.models import TaskModel


class EvaluationConfig(TaskModel):
    provider: Literal["fake"] = "fake"
    model: Literal["seacf-fake-v1"] = "seacf-fake-v1"
    max_attempts: Annotated[int, Field(ge=1, le=5)] = 3
    request_timeout: Annotated[float, Field(gt=0, le=300)] = 60
    run_timeout: Annotated[float, Field(gt=0, le=3600)] = 600
    retry_base_seconds: Annotated[float, Field(ge=0, le=30)] = 1
    max_input_tokens: Annotated[int, Field(ge=1, le=8_000_000)] = 524_288
    max_output_tokens: Annotated[int, Field(ge=1, le=1_048_576)] = 32_768
    max_run_tokens: Annotated[int, Field(ge=1, le=50_000_000)] = 3_000_000
    coaching: bool = True
